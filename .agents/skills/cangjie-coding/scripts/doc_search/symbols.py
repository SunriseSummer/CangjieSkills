"""Resolve declaration shapes before scoring prose.

FTS5 folds case and splits identifiers. Recheck each candidate against the
declaration so Max (a property) and max (a method) remain distinct, and a
symbol in a parameter list cannot impersonate the owner of a method.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
import re

from .backend import current_backend
from .content import searchable_page_content
from .intent import edit_one

_IDENT = r"[A-Za-z_][A-Za-z_0-9]*"
_QUALIFIED = re.compile(
    rf"(?<![\w.])(?P<package>stdx?\.(?:[a-z_]\w*\.)+)?"
    rf"(?:(?P<owner>[A-Z]\w*)(?:<[^<>\n]{{1,100}}>)?\.)?"
    rf"(?P<name>@?{_IDENT})(?![\w.])",
    re.ASCII,
)
_MEMBER = re.compile(
    rf"^([A-Z]\w*)[^.]*\.(?:(?:static|func|prop|mut) )*({_IDENT})\b", re.ASCII
)
_NAME = re.compile(rf"^(@?{_IDENT})(?:$|[<( ])")
_EXTENSION = re.compile(rf"适用扩展：\[extend(?:<[^>]+>)? ({_IDENT})\b", re.ASCII)
_API_KINDS = {"api-member", "api-member-index", "api-type"}


@dataclass(frozen=True)
class Reference:
    package: str
    owner: str
    name: str
    standalone: bool

    def expression(self) -> str:
        # All interpolated tokens have already passed the ASCII identifier grammar.
        name = self.name.lstrip("@")
        if self.owner:
            return f'title : ("{self.owner}" AND "{name}")'
        if not self.package:
            return f'title : "{name}"'
        return f'title : "{name}" AND symbols : "{self.package.split(".")[-1]}"'

    def match(self, record: dict) -> int:
        """Return 3 for exact spelling, 2 for case folding and 1 for a near miss."""
        if (
            record["kind"] not in _API_KINDS
            or self.package
            and record.get("package") != self.package
        ):
            return 0
        title = record["title"]
        if not self.owner:
            head = _NAME.match(title)
            if not head or _MEMBER.match(title):
                return 0
            actual = head[1]
            if actual == self.name:
                return 3
            return 2 if actual.casefold() == self.name.casefold() else 0

        member = _MEMBER.match(title)
        if not member:
            return 0
        receiver, action = member.groups()
        if action.casefold() == self.name.casefold():
            if receiver.casefold() == self.owner.casefold():
                return 3 if (receiver, action) == (self.owner, self.name) else 2
            if self.owner in _EXTENSION.findall(
                searchable_page_content(record["path"])
            ):
                return 3 if action == self.name else 2
            if len(self.owner) >= 5 and edit_one(
                receiver.casefold(), self.owner.casefold()
            ):
                return 1
        elif (
            receiver == self.owner
            and len(self.name) >= 5
            and edit_one(action.casefold(), self.name.casefold())
        ):
            return 1
        return 0


@lru_cache(maxsize=256)
def reference(query: str) -> Reference | None:
    """Use the first explicit call target; later names may be arguments."""
    clean = query.strip().strip("`")
    # Peel inner type arguments without interpreting ordinary comparisons.
    # Nested generics remain bounded even for malformed editor selections.
    for _ in range(6):
        stripped = re.sub(
            r"(?<=\w)<[A-Za-z0-9_,. ]{1,128}>(?=[>,.])", "", clean, flags=re.ASCII
        )
        if stripped == clean:
            break
        clean = stripped
    global_call = None
    for match in _QUALIFIED.finditer(clean):
        package, owner, name = match.groups()
        if not (package or owner):
            # A lowerCamelCase function in prose has more evidence than a
            # common English word. Prefer a qualified reference if present.
            if global_call is None and re.match(r"[a-z][a-z0-9_]*[A-Z]", name):
                global_call = Reference("", "", name, False)
            continue
        return Reference(
            (package or "").rstrip("."),
            owner or "",
            name,
            match.start() == 0 and clean[match.end() :].strip() in {"", "()"},
        )
    return global_call


def exact_declarations(ref: Reference, domains: set[str], kinds: set[str]):
    """Fast route for a bare symbol. Return only actual declarations."""
    selected = kinds & _API_KINDS if kinds else _API_KINDS
    if not selected:
        return []
    hits = current_backend().candidates(
        ref.expression(), domains, selected, weighted=True, limit=128
    )
    exact = [(r, weight) for r, weight in hits if ref.match(r) == 3]
    # A bare overload should open its table, not arbitrary instantiations.
    groups = {r["id"] for r, _ in exact if r["kind"] == "api-member-index"}
    return [(r, weight) for r, weight in exact if r.get("parent") not in groups]


def qualified_candidates(query, records, scores, domains):
    """Rerank precise references; allow descriptive queries in non-API domains."""
    ref = reference(query)
    if not ref or any(scores[rec["id"]] == 1000 for rec in records):
        return records, {}
    evidence = {r["id"]: ref.match(r) for r in records}
    strongest = max(evidence.values(), default=0)
    # With an additional question the type is a receiver, not the answer.
    if not ref.standalone and any(
        r["kind"] == "api-type" and evidence[r["id"]] == 3 for r in records
    ):
        return records, {}
    # Prefixes such as std.collection.concurrent may themselves name a package.
    full_name = f"{ref.package}.{ref.name}"
    if not ref.owner and any(rec["id"] == full_name for rec in records):
        return records, {}
    if strongest:
        if (
            strongest == 1
            and len({r["title"] for r in records if evidence[r["id"]]}) != 1
        ):
            return [], {}
        if ref.standalone:
            records = [r for r in records if evidence[r["id"]] == strongest]
        elif strongest == 3:
            # A prose tail can make the wrong casing look relevant. Preserve
            # both declarations only if both spellings occur explicitly.
            records = [
                r
                for r in records
                if evidence[r["id"]] not in {1, 2} or r["title"] in query
            ]
        return records, evidence
    if domains and domains <= {"examples", "tools", "language", "guides"}:
        return records, {}
    # Guide text may use a valid inherited call with no direct member record.
    # An explicit but unsupported call must not silently return an unrelated API.
    if (
        not ref.owner
        and not ref.package
        and (ref.name + "(" in query or "调用" in query)
    ):
        if not any(ref.name in searchable_page_content(r["path"]) for r in records):
            return [], {}
    if ref.owner:
        full_name = f"{ref.owner}.{ref.name}"
        if not any(full_name in searchable_page_content(r["path"]) for r in records):
            return [], {}
    return records, {}
