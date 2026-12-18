"""Fit symmetric boosted trees with a per-query softmax and a fixed outside score."""

from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
import math
import random
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import search_docs as search
from doc_search import discovery, operations, receiver
from doc_search.intent import unsupported_request
from doc_search.backend import current_backend
from doc_search.operation_ranker import cues
from doc_search.signals import Plan
from maintenance import train_discovery, train_ranker


def examples():
    yield from train_discovery.examples()
    yield from json.loads((train_ranker.DATA / "operations-dev106.json").read_text(encoding="utf-8"))


def prepare(item):
    q = item["query"]
    domains = {item["domain"]} if item.get("domain") else set()
    terms = search.routing_terms_for(q)
    # Use the same development question population as train_discovery.
    plan = Plan.build(q, terms, True)
    if not discovery.eligible(q, plan, domains) or unsupported_request(q):
        return None
    local = receiver.candidates(q, terms, domains)
    choices = local[0] if local else ()
    proposal = discovery.predict(q, plan, domains, choices)
    if not proposal:
        return None
    candidates = list(operations.features(q, plan, domains, choices, proposal))
    targets = [i for i, (record, _) in enumerate(candidates) if record["path"] in item["relevant"]]
    return [row for _, row in candidates], targets


def bins(rows, size=16):
    """Discretize columns once. Thresholds are actual feature values."""
    from bisect import bisect_left

    result = {}
    for j, column in enumerate(zip(*rows, strict=True)):
        values = sorted(set(column))
        if len(values) == 1:
            continue
        if len(values) > size:
            mid = sorted(column)
            cuts = set(mid[k * len(mid) // size] for k in range(1, size))
            cuts.update(values[k * len(values) // 6] for k in range(6))
            cuts.discard(values[-1])
            cuts = sorted(cuts)
        else:
            cuts = values[:-1]
        result[j] = cuts, bytes(bisect_left(cuts, x) for x in column)
    return result


def derivatives(sample, scores):
    """A missing target assigns unit probability to an additional logit fixed at zero."""
    rows = []
    for start, stop, correct in sample:
        denom = 1.0 + sum(math.exp(scores[i]) for i in range(start, stop))
        for i in range(start, stop):
            prob = math.exp(scores[i]) / denom
            residual = (1 / len(correct) if i in correct else 0) - prob
            rows.append((i, residual, prob * (1 - prob)))
    return rows


def split(column, n_nodes, assignments, sample):
    cuts, codes = column
    width = len(cuts) + 1
    grad = [0.] * (width * n_nodes)
    hess = [0.] * len(grad)
    for i, g, h in sample:
        k = assignments[i] * width + codes[i]
        grad[k] += g
        hess[k] += h
    gain = [0.] * len(cuts)
    for j in range(0, len(grad), width):
        g = sum(grad[j:j + width])
        h = sum(hess[j:j + width])
        left_g = left_h = 0.
        for b in range(len(cuts)):
            left_g += grad[j + b]
            left_h += hess[j + b]
            gain[b] += left_g * left_g / (1 + left_h) + (g - left_g) ** 2 / (1 + h - left_h)
    best = max(range(len(gain)), key=gain.__getitem__)
    return gain[best], best


def fit(groups, *, trees=192, depth=4, rate=.15):
    rng = random.Random(9007)
    rows, bounds = [], []
    for candidates, correct in groups:
        start = len(rows)
        rows.extend(candidates)
        bounds.append((start, len(rows), tuple(start + i for i in correct)))
    columns = bins(rows)
    scores = [0.] * len(rows)
    for _ in range(trees):
        # Sample entire queries, so all competitors share a denominator.
        sample = derivatives(rng.sample(bounds, min(len(bounds), 320)), scores)
        layers = []
        nodes = [0] * len(rows)
        for d in range(depth):
            features = rng.sample(list(columns), min(20, len(columns)))
            (_, cut), feature = max(
                (split(columns[f], 1 << d, nodes, sample), f) for f in features
            )
            cuts, codes = columns[feature]
            layers.append((feature, cuts[cut]))
            nodes = [2 * a + (x > cut) for a, x in zip(nodes, codes, strict=True)]
        grad = [0.] * (1 << depth)
        hess = [1.] * len(grad)
        for i, g, h in sample:
            grad[nodes[i]] += g
            hess[nodes[i]] += h
        leaves = [round(rate * max(-2., min(2., g / h)), 8) for g, h in zip(grad, hess, strict=True)]
        scores = [s + leaves[k] for s, k in zip(scores, nodes, strict=True)]
        yield layers, leaves


def fit_intent(items):
    """A class-weighted logistic model protects examples and language questions."""
    members = {row[0] for row in current_backend().connection().execute(
        "SELECT path FROM documents WHERE kind IN ('api-member','api-member-index')"
    )}
    labeled = [(cues(r["query"]), int(not members.isdisjoint(r["relevant"]))) for r in items]
    counts = Counter(term for terms, _ in labeled for term in terms)
    weights = {term: 0. for term in sorted(counts) if counts[term] >= 5}
    accum = {k: 1. for k in weights}
    pairs = [(sorted(terms & weights.keys()), y) for terms, y in labeled]
    for _ in range(50):
        grad = {k: weights[k] * .25 for k in weights}
        for x, y in pairs:
            z = sum(weights[t] for t in x)
            diff = (1. / (1. + math.exp(-z)) - y) * (1 if y else 3.)
            for k in x:
                grad[k] += diff
        for k, g in grad.items():
            accum[k] += g * g
            weights[k] -= .6 * g / math.sqrt(accum[k])
    return {k: round(v, 6) for k, v in weights.items()}


def serialize(trees, intent):
    def encode(value):
        return json.dumps(value, separators=(",", ":"), ensure_ascii=False)

    # JSON is substantially cheaper to parse than a large Python AST under -B.
    lines = ['"""Generated by scripts/maintenance/train_operations.py."""', '', 'import json', '']
    lines += ['TREES = json.loads("""[', ",\n".join(map(encode, trees)), ']""")']
    terms = [encode(k) + ":" + encode(v) for k, v in intent.items()]
    blocks = [",".join(terms[i:i + 20]) for i in range(0, len(terms), 20)]
    lines += ['INTENT = json.loads("""{', ",\n".join(blocks), '}""")']
    return "\n".join(lines) + "\n"


def measure(data, predictor):
    counts = Counter()
    for rows, labels in data:
        scores = [predictor(x) for x in rows]
        order = sorted(range(len(rows)), key=scores.__getitem__, reverse=True)
        if labels:
            counts["positive"] += 1
            counts["first"] += order[0] in labels
            counts["five"] += bool(set(order[:5]).intersection(labels))
        else:
            counts["outside"] += 1
            counts["deferred"] += scores[order[0]] <= 0
    return dict(counts)


def split_by_target(data):
    """Group by the answer so paraphrases cannot straddle the diagnostic split."""
    train, valid = [], []
    for item, group in data:
        keys = item["relevant"] or [item["query"]]
        folds = {int(hashlib.sha256(key.encode()).hexdigest(), 16) % 4 for key in keys}
        # Omit mixed groups so no target straddles this split.
        if 0 not in folds:
            train.append(group)
        elif folds == {0}:
            valid.append(group)
    return train, valid


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "build/operation_model.py")
    parser.add_argument("--compare", action="store_true", help="compare depths on a development split")
    args = parser.parse_args()
    items = list(examples())
    data = [(r, group) for r in items if (group := prepare(r))]
    if args.compare:
        # A diagnostic for the new stage. Earlier rankers have seen part of
        # this development corpus. Report transfer on independent labels.
        train, valid = split_by_target(data)
        print("linear", measure(valid, lambda x: x[operations.LINEAR_SCORE]), flush=True)
        for depth in (3, 4, 5, 6):
            trees = list(fit(train, depth=depth))
            print(depth, measure(valid, lambda x: operations.score(x, trees)), flush=True)
    trees = list(fit([group for _, group in data]))
    weights = fit_intent(items)
    print(len(data), "groups", sum(len(xs) for _, (xs, _) in data), "candidates",
          len(trees), "trees", len(weights), "intent weights")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(serialize(trees, weights), encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
