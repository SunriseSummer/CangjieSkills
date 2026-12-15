"""Reject weak matches before showing a shortlist to the Agent."""

import re

from .intent import APPLICATION
from .query import folded_term_present
from .signals import GENERIC, STOP
from .symbols import reference


def qualified_member(query, record):
    """An explicit Type.member inside a longer request anchors its API leaf."""
    if record["kind"] not in {"api-member", "api-member-index"}:
        return False
    owner = record["id"].rsplit(".", 1)[0].split(".")[-1].casefold()
    member = record["title"].rsplit(".", 1)[-1].casefold()
    return any(
        left.casefold() == owner and right.casefold() == member
        for left, right in re.findall(r"([A-Z][A-Za-z0-9_]*)\.([A-Za-z_][A-Za-z0-9_]*)", query)
    )


def admit(hits, query, plan, matches, anchors, operator, aliases):
    top = hits[0]
    label = (top.record["id"] + " " + top.record["title"]).casefold()
    if any(
        len(w) >= 3
        and any(w in h.record["title"] and h.record["kind"] == "example-leaf" for h in hits[:6])
        for w in aliases
    ):
        return hits
    if any(len(w) >= 2 and folded_term_present(label, w) for w in aliases) and top.record["kind"] in {
        "example-leaf",
        "guide-leaf",
    }:
        return hits
    if any(folded_term_present(label, w) for w in aliases) and (
        len(top.matched_terms) >= 2 or len(aliases) >= 2 or any(w in label for w in anchors)
    ):
        return hits
    ref = reference(query)
    if (
        ref
        and ref.owner
        and ref.name.lower() in label
        and ref.owner.lower() in top.record["id"].split(".")
    ):
        return hits
    if matches.get(top.record["id"]):
        return hits
    if any(clue in (top.record["id"] + " " + top.record["title"]).casefold() for clue in plan.concepts):
        return hits
    if qualified_member(query, top.record):
        return hits
    anchors = {x for x in anchors if x not in STOP | GENERIC}
    if (
        len(anchors) >= 2
        and not APPLICATION.search(query)
        and not anchors.intersection(top.matched_terms)
    ):
        return []
    if not any(plan.sufficient(set(hit.matched_terms), len(plan.primary)) for hit in hits[:3]):
        if len(plan.primary) > 10 and len(top.matched_terms) < 2 and not operator and not anchors:
            return []
        # A known type plus a matching intent alias (e.g. 线程 + ThreadLocal)
        # can be more specific than several accidental prose bigrams.
        name = top.record["id"].lower()
        has_alias = any(hint in name or hint in top.record["summary"].casefold() for hint in plan.hints)
        if not (
            (has_alias or operator)
            and (
                top.record["kind"]
                in {"guide-topic", "guide-leaf", "guide-index", "api-type", "example-leaf"}
                or any(x.isascii() and x in name for x in top.matched_terms)
            )
        ):
            return []
    return hits


def supported(terms, hits, query):
    """Avoid suggesting arbitrary matches from other ecosystems or broad prose."""
    if re.fullmatch(r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)+(?:\(\))?", query, re.ASCII):
        # A receiver by itself cannot attest to a method that does not exist.
        return any(set(terms).issubset(hit.matched_terms) for hit in hits)
    if len(terms) < 4 or not hits:
        return True
    usable = {x for x in terms if len(x) > 1 and x not in STOP | {"for", "if", "and", "or"}}
    if len(usable) <= 2:
        return True
    return any(
        len(usable.intersection(hit.matched_terms)) >= max(2, (len(usable) + 2) // 3)
        and bool(usable.intersection(hit.matched_terms) - GENERIC)
        for hit in hits[:5]
    )
