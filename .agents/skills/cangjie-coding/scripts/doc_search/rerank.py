"""Reorder natural-language candidates with a small, offline boosted tree ensemble.

Only structural features cross the model boundary. It never sees a query string,
a document identifier, a path, a token ID or an expected result.
"""

from __future__ import annotations

import math
import re
from array import array
from functools import lru_cache

from .rank_model import TREES
from .semantics import concepts
from .signals import STOP
from .symbols import reference
from .tokenizer import tokens, words

_LIMIT = 40
_KINDS = (
    "guide-leaf",
    "guide-topic",
    "guide-index",
    "api-member",
    "api-type",
    "api-extension",
    "example-leaf",
    "example-category",
)
_NOISE = STOP | {
    "the",
    "it",
    "there",
    "here",
    "its",
    "me",
    "where",
    "if",
    "at",
    "for",
    "or",
    "value",
    "which",
    "that",
}


@lru_cache(maxsize=4096)
def pieces(value):
    return frozenset(tokens(value)) - _NOISE


def _signals(group, fields):
    return [len(field & group) for field in fields]


def features(query, plan, args, hits):
    """Generate field coverage, lexical proximity and agreement between channels."""
    primary = set(plan.primary) - _NOISE
    semantic = set(concepts(query))
    expansions = set(tokens(" ".join((*plan.hints, *plan.concepts))))
    names = [
        w.casefold() for w in words(query) if w.isascii() and len(w) > 1 and w.casefold() not in _NOISE
    ]
    subject = names[:1]
    anchors = set(names)
    literal = query.casefold()
    domains = set(args.domain or ())
    n = len(hits)
    ref = reference(query)
    qgrams = primary | semantic | anchors
    candidates = []
    for h in hits[:_LIMIT]:
        r = h.record
        label = re.sub(r"^[.\d ]+", "", r["title"]).strip("`\\ ").lower()
        section = r["id"].split(".")
        parent = pieces(" ".join(section[1:-1]))
        head, summary = pieces(label), pieces(r.get("summary", ""))
        signature = pieces(" ".join(r.get("signatures", [])) or r.get("signature", ""))
        own = pieces(label.rsplit(".", 1)[-1])
        candidates.append((r, label, section, (head, own, parent, summary, signature)))
    # Candidate-local inverse document frequency highlights the discriminating
    # part of a question even when the whole short list is about one class.
    df = {}
    for _, _, _, fields in candidates:
        for w in qgrams.intersection(fields[0] | fields[2] | fields[3]):
            df[w] = df.get(w, 0) + 1
    weights = {w: math.log((1 + len(candidates)) / (1 + count)) for w, count in df.items()}
    for index, (r, label, section, fields) in enumerate(candidates):
        hit = hits[index]
        head, own, parent, summary, signature = fields
        local = head | summary
        selected = local | parent
        desired = qgrams & selected
        # Sort to keep floating point accumulation independent of hash seed.
        idf = sum(weights[w] for w in sorted(desired))
        matches = hit.matched_terms
        vals = [
            index,
            hit.score,
            hit.score - hits[0].score,
            len(matches),
            n,
            len(primary),
            len(semantic),
            len(anchors),
            len(expansions),
            len(head),
            len(own),
            len(summary),
            len(parent),
            len(signature),
            *[int(r["kind"] == k) for k in _KINDS],
            int(r.get("domain") in domains),
            int(bool(domains)),
            int(section[0] == "tools"),
            int(section[0] == "language"),
            int(query.isascii()),
            int(any(x in literal for x in ("示例", "例子", "完整", "example", "代码", "演示"))),
            int(ref is not None and bool(ref.owner)),
            int(hit.approximate),
            int(len(label) > 1 and label in literal),
            int(bool(subject and subject[0] in parent)),
            int(bool(subject and subject[0] in head)),
            int(bool(subject and label.startswith(subject[0] + "."))),
            int(bool(subject and subject[0] in section)),
            len(set(matches) & (head | summary)),
            len(anchors.intersection(section)),
            *_signals(primary, fields),
            *_signals(semantic, fields),
            *_signals(anchors, fields),
            *_signals(expansions, fields),
            len(desired),
            idf,
            len(desired) / max(1, len(qgrams)),
            len(local & qgrams) / max(1, len(local)),
            len(own & qgrams) / max(1, len(own)),
            int(bool(primary & parent) and bool(semantic & own)),
            len(own & (primary | expansions | semantic)),
            len(anchors - selected),
            len(semantic - selected),
            len((anchors - set(subject)) & own),
        ]
        yield vals


def predict(row):
    """Flat nodes contain feature, threshold, right offset. Left is the next node."""
    # CART thresholds are fitted against float32 feature values.
    row = array("f", row)
    score = 0.0
    for tree in TREES:
        pos = 0
        while (key := tree[pos]) >= 0:
            pos += 3 if row[key] <= tree[pos + 1] else tree[pos + 2]
        score += tree[pos + 1]
    return score


def rerank(query, plan, args, hits):
    if len(hits) < 2 or not TREES:
        return hits
    # Use a common positive offset to keep learned candidates ahead of the
    # unscored tail. Absolute values are not probabilities.
    promoted = hits[:_LIMIT]
    rows = list(features(query, plan, args, hits))
    for hit, row in zip(promoted, rows, strict=True):
        margin = predict(row)
        if getattr(args, "explain", False):
            hit.evidence += (f"tree-margin={margin:.3f}",)
        hit.score = 100000 + round(1000 * margin) + min(200, hit.score // 15)
    promoted.sort(key=lambda h: (-h.score, h.record["path"]))
    return promoted + hits[_LIMIT:]
