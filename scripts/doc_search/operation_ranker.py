"""Fuse operation and general search results without comparing different models' logits."""

from __future__ import annotations

import math
import re
from collections import Counter

from .models import Hit
from .query import folded_term_present
from .tokenizer import words


def cues(query):
    """Short words, Han pairs and question shape. No candidate identities."""
    out = {"BIAS"}
    for word in words(query):
        if word.isascii():
            if len(word) <= 14:
                out.add(word.lower())
            if len(word) >= 3 and word[0].isupper() and any(c.islower() for c in word[1:]):
                out.add("TYPE")
        else:
            out.update(word[i:i + 2] for i in range(len(word) - 1))
    if query.isascii():
        out.add("EN")
    if re.search(r"[={}<>();~+]", query):
        out.add("CODE")
    if query.endswith(("?", "？")):
        out.add("ASK")
    if len(query) >= 40:
        out.add("LONG")
    return out


def order(hits, ranked, intent):
    """Return the new first page, or defer to the original list."""
    current = [h.record["id"] for h in hits[:5]]
    keys = [record["id"] for _, record in ranked]
    best = ranked[0][0]
    if not current:
        # Unsupported symbols are rejected upstream. An uncorroborated
        # operation needs evidence from both heads to recover an empty page.
        return keys[:5] if intent >= 1 and best >= -1.5 else []
    first = hits[0].record["kind"]
    member = first in {"api-member", "api-member-index"}
    if best < (-2.5 if member else -1.5) or (first == "guide-leaf" and best < 1.5):
        return []

    # Protect a winner that both routes place near the top. Require more
    # evidence to replace an existing declaration than a type overview.
    # Override near-agreement only with one supported declaration or
    # a decisive lead (four logit units, roughly 55:1 pairwise odds).
    second = ranked[1][0] if len(ranked) > 1 else 0
    decisive = best >= 1.5 and (second <= 0 or best - second >= 4)
    promote = decisive or (best > (1.5 if member else 0) and current[0] not in keys[:3])
    winner = keys[0] if promote else current[0]
    # Reciprocal rank fusion. At page size five, use offset 4 (zero-based)
    # and a modest preference for the specialized route on operation queries.
    votes = Counter({k: 1 / (4 + i) for i, k in enumerate(current)})
    for i, key in enumerate(keys):
        votes[key] += 1.25 / (4 + i)
    del votes[winner]
    return [winner] + [key for key, _ in votes.most_common(4)]


def refine(query, plan, domains, choices, initial, hits, args):
    # A member signature alone cannot answer requests for imports or examples.
    if (hits and hits[0].record["kind"] in {"example-leaf", "guide-leaf"}
            and re.search(r"示例|例子|样例|导入语句|\b(?:imports?|examples?|sample)\b", query, re.I)):
        return hits

    from .operation_model import INTENT, TREES
    from .operations import features, score

    intent = math.fsum(INTENT.get(k, 0) for k in cues(query))
    if intent < 0 and any(not hit.record["kind"].startswith("api-") for hit in hits[:2]):
        return hits
    if not hits and intent < 1:
        return hits
    items = features(query, plan, domains, choices, initial)
    ranked = [(score(row, TREES), record) for record, row in items]
    ranked.sort(key=lambda pair: -pair[0])
    if not ranked:
        return hits
    ids = order(hits, ranked, intent)
    if not ids or ids == [h.record["id"] for h in hits[:5]]:
        return hits

    from .hybrid import fields_for

    previous = {hit.record["id"]: hit for hit in hits}
    evidence = {record["id"]: (s, record) for s, record in ranked}
    page = []
    base = hits[0].score if hits else 100000
    for pos, key in enumerate(ids):
        hit = previous.get(key)
        if hit is None:
            margin, record = evidence[key]
            # Do not fill unused slots with very weak, unrelated declarations.
            if margin < -4.25:
                continue
            _, text = fields_for(record)
            matched = tuple(t for t in plan.primary if folded_term_present(text, t))
            hit = Hit(0, record, matched)
        if getattr(args, "explain", False) and key in evidence:
            hit.evidence += (f"operation-margin={evidence[key][0]:.3f}", f"operation-intent={intent:.3f}")
        hit.score = base + (len(ids) - pos) * 1000
        page.append(hit)
    return [*page, *(h for h in hits if h.record["id"] not in ids)]
