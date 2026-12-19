"""Follow explicit declaration edges. Never guess an owner from a member name."""

from __future__ import annotations

import re
from functools import lru_cache

from . import receiver
from .backend import current_backend
from .query import domain_match
from .scoped import api_hit

_TYPE = r"[A-Z]\w+"
_BASE = re.compile(rf"(?:open |abstract )*({_TYPE}) <: ({_TYPE})", re.ASCII)
_RESULT = re.compile(rf": (?:\?({_TYPE})|Option<({_TYPE})>|({_TYPE}))$", re.ASCII)
_HIDDEN = re.compile(r"\b(?:private|internal|protected|static)\b")


@lru_cache(maxsize=512)
def members(backend, key):
    table = {}
    for child in backend.children(key):
        if child["kind"] in {"api-member", "api-member-index"}:
            table.setdefault(child["title"].rsplit(".", 1)[-1], []).append(child)
    return table


def owner_record(name, package, domains):
    backend = current_backend()
    choices = [
        r for key, _ in receiver.type_names(backend).get(name, ())
        for r in backend.exact(key)
        if (not package or r.get("package") == package) and domain_match(r, domains)
        and r.get("availability") != "quarantined"
    ]
    return choices[0] if len(choices) == 1 else None


def single_base(owner):
    match = _BASE.fullmatch(owner.get("signature", ""))
    return match[2] if match and owner["title"] == match[1] else None


def resolve(owner, action, domains):
    """Follow only single, non-generic, same-package base declarations."""
    backend = current_backend()
    path = set()
    while owner and owner["id"] not in path:
        path.add(owner["id"])
        choices = members(backend, owner["id"]).get(action, [])
        if choices:
            if len(choices) != 1 or choices[0].get("availability") != "documented":
                break
            record = choices[0]
            if len(path) > 1 and (action == "init" or not record.get("signatures")
                                  or any(_HIDDEN.search(s) for s in record["signatures"])):
                break
            return record
        if not (base := single_base(owner)):
            break
        owner = owner_record(base, owner["package"], domains)
    return None


def follow(owner, actions, domains):
    """A dotted path is a lookup request, not a promise of valid call syntax."""
    result = []
    optional = False
    for index, action in enumerate(actions):
        if not owner or action == "init":
            return None
        record = resolve(owner, action, domains)
        if not record or not record.get("signatures") or any(_HIDDEN.search(s) for s in record["signatures"]):
            return None
        inherited = owner["id"] != record["parent"]
        if len(actions) == 1 and not inherited:
            return None  # Preserve the existing exact / overload route.
        phrase = f"{owner['title']}.{action}"
        hit = api_hit(phrase, record, "inherited" if inherited else "result-member")
        if optional:
            hit.evidence += ("unwrap-option",)
        result.append(hit)
        if index + 1 == len(actions):
            break
        # Enumerate every overload. A single unknown or conflicting result
        # type makes a subsequent hop ambiguous. Never strip a container.
        targets = set()
        for sig in record["signatures"]:
            if not (match := _RESULT.search(sig)):
                return None
            targets.add((match[1] or match[2] or match[3], match[3] is None))
        if len(targets) != 1:
            return None
        name, optional = targets.pop()
        owner = owner_record(name, None, domains)
    return result
