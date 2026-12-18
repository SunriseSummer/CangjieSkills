"""Regression checks for the contract model, its training boundary and overload display."""
import argparse
import math
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import search_docs as search
from doc_search.contract_model import TREES
from doc_search.output import hit_payload
from maintenance import train_contracts
from maintenance.upgrade import ALL_CORPORA, LABELS, read


def lookup(query, limit=1, **filters):
    args = argparse.Namespace(domain=[], kind=[], strategy="hybrid", all_terms=False, explain=True, max_results=limit)
    vars(args).update(filters)
    return search.manifest_hits(query, search.routing_terms_for(query), args)


class ContractTests(unittest.TestCase):
    def test_separate_targets_and_queries(self):
        def inventory(rows):
            return ({r["query"].strip().casefold() for r in rows}, {t for r in rows for t in r["relevant"]})

        prior = [*train_contracts.training.examples()]
        for name in ALL_CORPORA:
            if name != "contracts106":
                prior.extend(read(LABELS / (name + ".json")))
        dev, held = (read(LABELS / name) for name in ("contracts-dev106.json", "contracts106.json"))
        self.assertEqual(list(train_contracts.examples()), [*train_contracts.training.examples(), *dev])
        for rows in (dev, held):
            queries, targets = inventory(rows)
            others, occupied = inventory(prior)
            self.assertEqual(len(queries), len(rows))
            self.assertEqual(len(targets), sum(bool(r["relevant"]) for r in rows))
            self.assertTrue(queries.isdisjoint(others))
            self.assertTrue(targets.isdisjoint(occupied))
            prior.extend(rows)

    def test_model_schema(self):
        rows, _ = train_contracts.prepare(read(LABELS / "contracts-dev106.json")[0])
        self.assertLessEqual(len(rows), 64)
        self.assertTrue(TREES)
        for splits, leaves in TREES:
            self.assertEqual(len(leaves), 1 << len(splits))
            self.assertTrue(all(map(math.isfinite, leaves)))
            self.assertTrue(all(0 <= i < len(rows[0]) and math.isfinite(t) for i, t in splits))

    def test_receiver_and_argument_are_distinct(self):
        q = "Int16 要怎么写进 Hasher 组合哈希？"
        top = lookup(q)[0]
        self.assertIn("write(value: Int16)", top.record["signature"])
        self.assertEqual(top.record["parent"], lookup("Hasher.write")[0].record["id"])
        self.assertTrue(any(s.startswith("contract-gap=") for s in top.evidence))
        page = lookup(q, 5)
        self.assertEqual(top.record["id"], page[0].record["id"])
        self.assertEqual(len({x.record["id"] for x in page}), len(page))
        for args in (dict(domain=["tools"]), dict(kind=["api-type"]), dict(strategy="rules"), dict(all_terms=True)):
            for hit in lookup(q, 5, **args):
                self.assertFalse(any(s.startswith("contract-") for s in hit.evidence))
        self.assertEqual(lookup("std.core.Hasher.writeExactlyOnce"), [])

    def test_unconstrained_family_does_not_claim_an_arbitrary_contract(self):
        q = "StringBuilder.append"
        hit = lookup(q)[0]
        payload = hit_payload(hit)
        self.assertEqual(payload["kind"], "api-member-index")
        self.assertNotIn("focused_contracts", payload)
        self.assertNotIn("ordinary_use_ready", payload)
        self.assertNotEqual(payload["summary"], hit.record["summary"])
        text = search.rendered(search.print_manifest, [hit], q)
        self.assertIn("append(b: Bool)", text)
        self.assertNotIn(hit.record["summary"], text)
        self.assertNotIn("exact overload", text)
        self.assertIn("append(n: Float32)", lookup("StringBuilder 追加 Float32 字符串表示")[0].record["signature"])
