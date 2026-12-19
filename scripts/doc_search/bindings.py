"""Bind short IDE-style symbol lists to declarations before ranking descriptions."""

from __future__ import annotations

import re

from . import receiver
from .backend import current_backend
from .query import domain_match, routing_terms_for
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
_TYPES = re.compile(rf"({_PACKAGE})[ .]({_OWNER}(?:[ ,]+{_OWNER}){{1,5}})", re.ASCII)
_FUNCTION = re.compile(rf"({_PACKAGE})\s+([a-z_]\w*(?:\(\))?(?:[ ,]+[a-z_]\w*(?:\(\))?){{0,5}})", re.ASCII)
_QUESTION = re.compile(rf"({_PACKAGE})[ .]({_OWNER}){_GENERIC}\s+(.+)", re.ASCII)


def owner_record(name, package, domains):
    backend = current_backend()
    choices = [
        r for key, _ in receiver.type_names(backend).get(name, ())
        for r in backend.exact(key)
        if (not package or r.get("package") == package) and domain_match(r, domains)
        and r.get("availability") != "quarantined"
    ]
    return choices[0] if len(choices) == 1 else None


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


def bind(query, domains):
    """Require direct evidence. Leave ambiguous receivers and constraints to normal search."""
    text = query.strip().strip("`")
    if " " not in text and "," not in text and "<" not in text:
        # A pasted result ID is a navigation request. It should disclose the
        # same direct members as its type name, without a random second hit.
        if text.startswith(("std.", "stdx.")):
            records = current_backend().exact(text)
            if len(records) == 1:
                record = records[0]
                if (record["id"] == text and record["kind"] in {"api-type", "api-package"}
                        and record.get("availability") != "quarantined" and domain_match(record, domains)):
                    reason = "bound-type" if record["kind"] == "api-type" else "bound-package"
                    return [api_hit(text, record, reason)]
        return None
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
        return None
    if not actions:
        return [api_hit(query, owner, "bound-type")]
    # Direct children keep an overloaded family intact. An extension or a
    # method of an unrelated type must never masquerade as a direct member.
    records = current_backend().children(owner["id"])
    names = dict.fromkeys(s.removeprefix(name + ".").removesuffix("()") for s in re.split("[ ,]+", actions))
    result, missing = [], []
    for action in names:
        choices = [r for r in records if r["kind"] in {"api-member", "api-member-index"}
                   and r.get("availability") != "quarantined" and r["title"].rsplit(".", 1)[-1] == action]
        if len(choices) != 1:
            missing.append(action)
            continue
        # Sibling words appearing in an example are not overload constraints.
        phrase = f"{package + '.' if package else ''}{name}.{action}"
        hit = api_hit(phrase if len(names) > 1 else query, choices[0], "bound-member")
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
