"""Train a receiver-local bilingual verifier with sibling hard negatives and abstention."""

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import search_docs as search
from doc_search import grounding
from doc_search.signals import Plan
from maintenance import train_contracts, train_receiver


def groups():
    for item in train_contracts.examples():
        query = item["query"]
        if not grounding.eligible(query, Plan.build(query, search.routing_terms_for(query), True)):
            continue
        domains = {item["domain"]} if item.get("domain") else set()
        group = list(grounding.features(query, domains))
        if group:
            owners, records, rows = zip(*group)
            targets = [i for i, r in enumerate(records) if r["path"] in item["relevant"]]
            yield tuple(sorted(set(owners))), list(rows), targets


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--output", type=Path, default=ROOT / "build/grounding_model.py")
    cli.add_argument("--validate", action="store_true")
    args = cli.parse_args()
    samples = list(groups())
    if args.validate:
        for train, valid in train_receiver.folds(samples):
            weights = train_receiver.fit(train, "hard")
            print(json.dumps(train_receiver.metrics(valid, weights)))
    data = [(rows, targets) for _, rows, targets in samples]
    weights = train_receiver.fit(data, "hard")
    print(json.dumps(train_receiver.metrics(data, weights)))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(train_receiver.serialize(weights, "train_grounding"), encoding="utf-8")


if __name__ == "__main__":
    main()
