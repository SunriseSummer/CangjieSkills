"""Bind short IDE-style symbol lists to declarations before ranking descriptions."""

from __future__ import annotations

import re

from . import receiver, relations
from .backend import current_backend
from .query import domain_match, routing_terms_for
from .relations import owner_record
from .scoped import api_hit
from .symbols import Reference, exact_declarations

_PACKAGE = r"stdx?\.[a-z_]\w*(?:\.[a-z_]\w*)*"
_OWNER = r"[A-Z]\w+"
_GENERIC = r"(?:<[\w., ]{1,128}>)?"
_LIST = re.compile(
    rf"(?:(?P<package>{_PACKAGE})(?:\s+|\.))?(?P<owner>{_OWNER}){_GENERIC}"
    rf"(?:(?:\s+|\.)(?P<actions>[a-z_]\w*(?:\(\))?(?:[ ,]+(?:{_OWNER}\.)?[a-z_]\w*(?:\(\))?){{0,7}}))?",
    re.ASCII,
)
# Only the package may be separated by a space. A trailing package
# qualifier after a search term is not a chain of method calls.
_PATH = re.compile(
    rf"(?:({_PACKAGE})[ .])?({_OWNER})\.([a-z_]\w*(?:\.[a-z_]\w*)*)", re.ASCII,
)
_TYPES = re.compile(rf"({_PACKAGE})[ .]({_OWNER}(?:[ ,]+{_OWNER}){{1,5}})", re.ASCII)
_FUNCTION = re.compile(rf"({_PACKAGE})\s+([a-z_]\w*(?:\(\))?(?:[ ,]+[a-z_]\w*(?:\(\))?){{0,5}})", re.ASCII)
_QUESTION = re.compile(rf"({_PACKAGE})[ .]({_OWNER}){_GENERIC}\s+(.+)", re.ASCII)


def ordered(hits):
    # Retain the request order even when the next declaration matches more
    # distinct words. compact_routing_hits otherwise rewards diversity.
    for i, hit in enumerate(hits):
        hit.score -= i * 1000
    return hits


def package_members(package, actions, domains):
    """Only bind an ownerless list when each action identifies one declaration."""
    backend = current_backend()
    result = []
    for action in actions:
        # Overload leaves share a family. Keep the family and do not pick
        # one specialization or conflate homonyms on unrelated receivers.
        choices = backend.connection().execute(
            """SELECT d.id FROM documents d JOIN documents p ON p.id=d.parent_id
               WHERE d.package=? AND d.title GLOB ? AND d.availability='documented'
                 AND d.kind IN ('api-member','api-member-index')
                 AND p.kind IN ('api-type','api-extension') LIMIT 2""",
            (package, "*." + action),
        ).fetchall()
        if len(choices) != 1:
            return None
        record, = backend.exact(choices[0][0])
        if not domain_match(record, domains):
            return None
        result.append(api_hit(f"{package} {action}", record, "package-members"))
    return ordered(result)


def functions(match, domains):
    package, text = match.groups()
    actions = dict.fromkeys(s.removesuffix("()") for s in re.split("[ ,]+", text))
    # Several common words may ask for a package overview rather than calls.
    if len(actions) > 1 and not any(c.isupper() for c in text):
        return None
    declarations = [(action, exact_declarations(Reference(package, "", action, True), domains, set()))
                    for action in actions]
    if len(actions) > 1 and not any(choices for _, choices in declarations):
        return package_members(package, actions, domains)
    result = []
    for action, choices in declarations:
        if len(choices) != 1 or choices[0][0].get("availability") == "quarantined":
            return None
        result.append(api_hit(f"{package}.{action}", choices[0][0], "package-function"))
    return ordered(result)


_NAMED = re.compile(rf"(?:({_PACKAGE})\.)?({_OWNER})\.([a-z_]\w*)(?:\(\))?", re.ASCII)


def qualified_list(text, domains):
    """Resolve separate calls, not a call with a type argument or prose tail."""
    parts = re.split(r"[, ]+", text)
    package = parts.pop(0) if re.fullmatch(_PACKAGE, parts[0], re.ASCII) else ""
    if not 2 <= len(parts) <= 8 or not all(_NAMED.fullmatch(p) for p in parts):
        return None
    result = {}
    for part in parts:
        prefix, name, action = _NAMED.fullmatch(part).groups()
        if package and prefix and prefix != package:
            return None
        ref = Reference(prefix or package, name, action, True)
        choices = exact_declarations(ref, domains, set())
        if len(choices) != 1 or choices[0][0]["availability"] != "documented":
            return None
        record = choices[0][0]
        result[record["id"]] = api_hit(part, record, "bound-member")
    return ordered(list(result.values()))


def extension_list(package, name, actions, domains):
    """An extension package may differ from the package declaring the receiver."""
    if not actions or not owner_record(name, None, domains):
        return None
    items = list(dict.fromkeys(re.split(r"[, ]+", actions)))
    if len(items) < 2 or any("." in item for item in items):
        return None
    return qualified_list(" ".join(f"{package}.{name}.{item}" for item in items), domains)


def bind(query, domains):
    """Return None to fall back, or an empty list for a rejected explicit path."""
    text = query.strip().strip("`")
    if match := _PATH.fullmatch(text):
        package, name, actions = match.groups()
        owner = owner_record(name, package, domains)
        if "." in actions:
            # A prefix may be callable even when its result lacks the next
            # member. Never label that prefix as the answer to the chain.
            if not owner or actions.count(".") >= 4:
                return []
            return ordered(relations.follow(owner, actions.split("."), domains) or [])
        if owner and relations.single_base(owner):
            if result := relations.follow(owner, [actions], domains):
                return ordered(result)
    if " " not in text and "," not in text and "<" not in text:
        # A pasted result ID is a navigation request. It should disclose the
        # same direct members as its type name, without a random second hit.
        if text.startswith(("std.", "stdx.", "examples.", "tools.", "language.")):
            records = current_backend().exact(text)
            if len(records) == 1:
                record = records[0]
                if (record["id"] == text
                        and record.get("availability") != "quarantined" and domain_match(record, domains)):
                    reason = {"api-type": "bound-type", "api-package": "bound-package"}.get(record["kind"], "exact-id")
                    return [api_hit(text, record, reason)]
        return None
    if text.count(".") >= 2 and (result := qualified_list(text, domains)):
        return result
    if match := _TYPES.fullmatch(text):
        names = dict.fromkeys(re.split("[ ,]+", match[2]))
        records = [owner_record(name, match[1], domains) for name in names]
        if all(records):
            return ordered([api_hit(f"{match[1]}.{name}", r, "type-list")
                            for name, r in zip(names, records, strict=True)])
        return None
    if match := _FUNCTION.fullmatch(text):
        return functions(match, domains)
    match = _LIST.fullmatch(text)
    if not match:
        return None
    package, name, actions = match.groups()
    owner = owner_record(name, package, domains)
    if not owner:
        return extension_list(package, name, actions, domains) if package else None
    if not actions:
        return [api_hit(query, owner, "bound-type")]
    # Direct children keep an overloaded family intact. An extension or a
    # method of an unrelated type must never masquerade as a direct member.
    names = dict.fromkeys(s.removeprefix(name + ".").removesuffix("()") for s in re.split("[ ,]+", actions))
    result, missing = [], []
    for action in names:
        choice = relations.resolve(owner, action, domains)
        if not choice:
            missing.append(action)
            continue
        # Sibling words appearing in an example are not overload constraints.
        phrase = f"{package + '.' if package else ''}{name}.{action}"
        hit = api_hit(phrase if len(names) > 1 else query, choice,
                      "bound-member" if choice["parent"] == owner["id"] else "inherited")
        result.append(hit)
    if missing:
        # Two independent exact matches establish list intent. Do not guess
        # any missing member or reinterpret a qualified call or its arguments.
        if (len(result) < 2 or len(missing) >= len(result) or "." in actions or "(" in actions
                or text[match.start("actions") - 1] == "."):
            return None
        for hit in result:
            hit.evidence = ("partial-members", *missing)
    return ordered(result)


def question(query, domains):
    """Remove a verified package qualifier for the local model, never for global recall."""
    match = _QUESTION.fullmatch(query)
    if not match:
        return None
    package, name, tail = match.groups()
    owner = owner_record(name, package, domains)
    if not owner or not receiver.member_question(tail):
        return None
    local = f"{name} {tail}"
    rank = receiver.rank(local, routing_terms_for(local), domains)
    if not rank or not rank.confident or rank.choices != [(name, owner["id"])]:
        return None
    # An overload index is not a contract. The global pool can include
    # matching extensions and specific overloads absent from both local models.
    winner = rank.ranked[0][1]
    if winner["kind"] != "api-member":
        return None
    from .discovery import predict

    other = predict(local, rank.plan, domains, rank.choices)
    if other and other.ranked[0][0] > 0 and other.ranked[0][1]["id"] == winner["id"]:
        return rank
    return None


def retry_hint(query):
    """Suggest a new lookup on a miss, never report it as a hit."""
    text = query.strip().strip("`")
    path = _PATH.fullmatch(text)
    if path and "." in path[3]:
        prefix = text[:path.start(3)] + path[3].partition(".")[0]
        return f"无法核实整条路径。先查 `{prefix}`，按实际返回类型分步查询。"
    if match := re.fullmatch(r"(stdx?(?:\.[a-z_]\w*)+)[ .]([A-Z]\w+)", text, re.ASCII):
        owner = owner_record(match[2], None, set())
        if owner and owner["package"] != match[1]:
            return f"同名类型声明在 `{owner['package']}.{match[2]}`，请核对导入路径。"
    if match := re.fullmatch(r"([A-Z]\w+)\.([a-z_]\w*)", text, re.ASCII):
        owner = owner_record(match[1], None, set())
        if not owner:
            return ""
        functions = exact_declarations(Reference("", "", match[2], True), set(), set())
        argument = re.compile(rf"^[^(]+\(\w+: {match[1]}(?=[<,)])")
        choices = {r["package"] for r, _ in functions if r.get("availability") == "documented"
                   and r.get("parent") == r.get("package")
                   and any(argument.match(s) for s in r.get("signatures", []))}
        if len(choices) == 1:
            return f"同名顶层函数可接收 {match[1]}，请查 `{choices.pop()}.{match[2]}`。"
    return ""
