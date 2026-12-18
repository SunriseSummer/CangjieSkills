"""High precision routes for explicit references, quoted contracts and guide headings."""

from __future__ import annotations

import re
from functools import lru_cache

from .backend import current_backend
from .catalog import selected_domains, selected_kinds
from .hybrid import fields_for
from .models import Hit
from .query import domain_match, folded_term_present, routing_terms_for
from .sqlite_backend import METADATA_COLUMNS, as_record
from .symbols import reference

_PASCAL = re.compile(r"[A-Z][A-Za-z_0-9]*", re.ASCII)
_ARGUMENT = re.compile(
    r"\bpass\s+([a-z][a-z\d]*[A-Z]\w*)\s+to\b|"
    r"(?:调用|指定|使用|接收者调用|传入|设置|的)\s*`?([a-z][a-z\d]*[A-Z]\w*)\b"
    r"|\b([a-z][a-z\d]*[A-Z]\w*)\s*`?\s*(?:这个|该|命名|构造|具名|属性|参数|方法)",
    re.ASCII,
)
_NOISE = re.compile(r"[\s`\\]")
_NUM = re.compile(r"^\d+(?:\.\d+)*[. ]*")


def normalize(title):
    return _NOISE.sub("", _NUM.sub("", title)).casefold()


@lru_cache(maxsize=1)
def headings(backend):
    records = {
        i: (p, t)
        for i, p, t in backend.connection().execute(
            "SELECT id,parent_id,title FROM documents WHERE kind LIKE 'guide-%'"
        )
    }
    table = {}
    for doc in records:
        parts, seen = [], set()
        current = doc
        while current in records:
            if current in seen:
                raise ValueError("cycle in guide ancestry")
            seen.add(current)
            current, name = records[current]
            parts.insert(0, normalize(name))
        for start in range(1, len(parts)):
            for key in ("".join(parts[start:]), parts[0] + "".join(parts[start:])):
                if key and len(key) >= 5:
                    table.setdefault(key, set()).add(doc)
    return table


_TOOL = re.compile(r"\bcj[a-z]+(?:-[a-z]+)?\b", re.ASCII)


@lru_cache(maxsize=1)
def tool_sections(backend):
    """Inherit each manual's executable from its heading, not its path."""
    sections = {}
    for doc, parent, title in backend.connection().execute(
        "SELECT id,parent_id,title FROM documents WHERE domain='tools' ORDER BY level"
    ):
        if parent in sections:
            sections[doc] = sections[parent]
        elif match := _TOOL.match(title):
            sections[doc] = match[0]
    return sections


def tool_candidates(query, plan, winner, records):
    """Resolve a conflicting manual without losing legitimate cross-tool answers."""
    if winner.get("domain") != "tools":
        return []
    tools = set(_TOOL.findall(query))
    if len(tools) != 1:
        return []
    sections = tool_sections(current_backend())
    manual = sections.get(winner["id"])
    if not manual or manual in tools.union(plan.hints):
        return []
    return [r for r in records if sections.get(r["id"]) in tools]


@lru_cache(maxsize=128)
def members(backend, package, owner):
    # Resolve the declared receiver, excluding incidental occurrences in code.
    # Select only metadata. The CLI is bound to one read-only revision.
    prefix = owner + "*"
    return tuple(
        as_record(r)
        for r in backend.connection().execute(
            f"""SELECT {METADATA_COLUMNS}
           FROM documents WHERE package=? AND kind IN ('api-member','api-member-index','api-type')
           AND title GLOB ? ORDER BY id""",
            (package, prefix),
        )
        if re.split(r"[^a-zA-Z_0-9]", r["title"], 1)[0] == owner
    )


def _api_hit(query: str, record: dict, evidence: str) -> Hit:
    # Routing uses case-sensitive declarations, but diagnostics compare folded query terms.
    _, text = fields_for(record)
    matched = tuple(term for term in routing_terms_for(query) if folded_term_present(text, term))
    return Hit(200000, record, matched, evidence=(evidence,))


def route(query, args):
    """Return None to defer to FTS, [] only for a known unsupported requirement."""
    domains, kinds = selected_domains(args), selected_kinds(args)
    backend = current_backend()
    if domains and domains <= {"tools", "language"} and " " in query and not re.search("[？?]", query):
        ids = headings(backend).get(normalize(query), ())
        if len(ids) == 1:
            rec = backend.exact(next(iter(ids)))[0]
            if domain_match(rec, domains) and (not kinds or rec["kind"] in kinds):
                return [Hit(200000, rec, (rec["title"],), evidence=("guide-heading",))]
    ref = reference(query)
    if not ref or not ref.package:
        return None
    owner = ref.owner or ref.name
    if not _PASCAL.fullmatch(owner):
        return None
    records = members(backend, ref.package, owner)
    if not records:
        return None
    if domains and domains <= {"tools", "language", "examples", "guides"}:
        return None
    allowed = [r for r in records if domain_match(r, domains) and (not kinds or r["kind"] in kinds)]
    if not allowed:
        return None
    if not ref.owner and query.strip().strip("`") == f"{ref.package}.{owner}":
        types = [r for r in allowed if r["kind"] == "api-type"]
        if len(types) == 1:
            return [_api_hit(query, types[0], "qualified-type")]
    details = [r for r in allowed if r["kind"] != "api-type"]
    direct = [r for r in details if ref.owner and ref.match(r) == 3]
    if not direct and ref.owner:
        return None
    context = direct or records
    for found in _ARGUMENT.finditer(query):
        name = next(x for x in found.groups() if x)
        if not any(
            name in r["title"]
            or any(name in s for s in r.get("signatures", []))
            or name in r.get("signature", "")
            or name in r["summary"]
            for r in context
        ):
            return []
    if direct:
        groups = {r["id"] for r in direct if r["kind"] == "api-member-index"}
        if not re.search(
            r"\(|<|参数类型|重载|overload|\b(?:Float|U?Int)\d+", query.replace(owner, ""), re.ASCII
        ):
            direct = [r for r in direct if r["parent"] not in groups]
        if len(direct) == 1:
            return [_api_hit(query, direct[0], "qualified-declaration")]
    # Quoting a distinctive clause is common when looking up the original API
    # from an IDE tooltip. Check for literal source support before ranking.
    text = _NOISE.sub("", query)
    folded = text.casefold()
    exact, fallback = [], []
    for r in details:
        clause = _NOISE.sub("", _NUM.sub("", re.split(r"[。！？；\n]", r["summary"])[0]))
        if len(clause) >= 8 and clause.casefold() in folded:
            # Keywords can be distinguished solely by case, e.g. this / This.
            (exact if clause in text else fallback).append(r)
    exact = exact or fallback
    # Several overloads may repeat the same contract. Prefer their common
    # declaration when it states that contract too.
    indexes = {r["id"] for r in exact if r["kind"] == "api-member-index"}
    exact = [r for r in exact if r.get("parent") not in indexes]
    if len(exact) == 1:
        return [_api_hit(query, exact[0], "receiver-and-quote")]
    return None
