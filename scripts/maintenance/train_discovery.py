"""Fit the bilingual declaration ranker using only the explicit development sets."""

from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import search_docs as search
from doc_search import discovery, receiver
from doc_search.intent import unsupported_request
from doc_search.signals import Plan
from maintenance import train_receiver, train_ranker


def examples():
    yield from json.loads((train_ranker.DATA / "discovery-dev106.json").read_text(encoding="utf-8"))
    yield from train_receiver.examples()


def groups():
    for item in examples():
        query = item["query"]
        domains = {item["domain"]} if item.get("domain") else set()
        terms = search.routing_terms_for(query)
        plan = Plan.build(query, terms, True)
        if not discovery.eligible(query, plan, domains) or unsupported_request(query):
            continue
        options = receiver.candidates(query, terms, domains)
        pairs = list(discovery.features(query, plan, domains, options[0] if options else ()))
        if not pairs:
            continue
        targets = [i for i, (doc, _) in enumerate(pairs) if doc["path"] in item["relevant"]]
        # Group paraphrases by their answer, never split examples sharing a target.
        group = tuple(item["relevant"]) or (query,)
        yield group, [row for _, row in pairs], targets


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "build/discovery_model.py")
    parser.add_argument("--compare", action="store_true", help="compare objectives with five grouped folds")
    args = parser.parse_args()
    samples = list(groups())
    if args.compare:
        for loss in ("hard", "softmax"):
            result = Counter()
            for train, valid in train_receiver.folds(samples):
                result.update(train_receiver.metrics(valid, train_receiver.fit(train, loss, epochs=40)))
            print(loss, dict(result), flush=True)
    data = [(x, y) for _, x, y in samples]
    weights = train_receiver.fit(data, "hard", epochs=40)
    print(f"{len(data)} queries, {sum(len(x) for x, _ in data)} candidates, {len(weights)} coefficients")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(train_receiver.serialize(weights, "train_discovery"), encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
