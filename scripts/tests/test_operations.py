"""Training separation, score semantics and installed operation search."""

import json
import math
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

from doc_search import operations
from doc_search.models import Hit
from doc_search.operation_model import INTENT, TREES
from doc_search.operation_ranker import order
from maintenance import train_operations as training
from maintenance.retrieval_guard import losses
from maintenance.upgrade import ALL_CORPORA, LABELS, read

CLI = ROOT / ".agents/skills/cangjie-coding/scripts/search_docs.py"


def search(query, *args):
    cmd = [sys.executable, "-I", "-S", "-B", CLI, "--query", query, "--json", "--explain"]
    return json.loads(subprocess.check_output([*cmd, *args], timeout=30))


def labels(name):
    return read(LABELS / (name + ".json"))


class OperationTests(unittest.TestCase):
    def test_separate_development_and_evaluation(self):
        def inventory(rows):
            return ({r["query"].strip().casefold() for r in rows},
                    {p for r in rows for p in r["relevant"]})

        development = list(training.examples())
        added = labels("operations-dev106")
        self.assertEqual(len(added), len(inventory(added)[0]))
        self.assertEqual(development, [*training.train_discovery.examples(), *added])
        for name in ALL_CORPORA:
            texts, paths = inventory(labels(name))
            queries, targets = inventory(development if name == "operations106" else added)
            self.assertTrue(texts.isdisjoint(queries), name)
            self.assertTrue(paths.isdisjoint(targets), name)
        held = inventory(labels("operations106"))[1]
        for name in ALL_CORPORA:
            if name != "operations106":
                self.assertTrue(held.isdisjoint(inventory(labels(name))[1]), name)

    def test_tree_schema_and_leaf_order(self):
        rows, _ = training.prepare(labels("operations-dev106")[0])
        width = len(rows[0])
        self.assertTrue(INTENT and all(map(math.isfinite, INTENT.values())))
        self.assertTrue(TREES)
        for splits, leaves in TREES:
            self.assertEqual(len(leaves), 1 << len(splits))
            self.assertTrue(all(map(math.isfinite, leaves)))
            for feature, cut in splits:
                self.assertTrue(0 <= feature < width and math.isfinite(cut))
        toy = [([(0, 1), (1, 2)], [10, 11, 12, 13])]
        self.assertEqual(operations.score([1, 3], toy), 11)
        self.assertEqual(operations.score([2, 2], toy), 12)
        self.assertTrue(all(math.isfinite(operations.score(row, TREES)) for row in rows))

    def test_listwise_targets_and_outside_option(self):
        sample = [(0, 2, (0, 1)), (2, 3, ())]
        a, b, c = training.derivatives(sample, [0., 0., 0.])
        self.assertAlmostEqual(a[1], .5 - 1 / 3)
        self.assertAlmostEqual(a[2], 2 / 9)
        self.assertEqual(a[1:], b[1:])
        self.assertEqual(c, (2, -.5, .25))

    def test_width_and_precision(self):
        for text, expected in [("32 位无符号整数", "uint32"), ("signed 16-bit integer", "int16"),
                               ("half-precision float", "float16"), ("双精度", "float64")]:
            self.assertEqual(operations.numeric_types(text), {expected})
        for phrase in ("a single byte", "a double-ended queue", "http status 416"):
            self.assertFalse(operations.numeric_types(phrase))

    def test_abstention_and_shared_winner(self):
        a, b = (dict(id=k, kind="api-member") for k in ("a", "b"))
        hits = [Hit(100, a, ())]
        self.assertEqual(order([], [(4., b)], -1), [])
        self.assertEqual(order([], [(-3., b)], 2), [])
        self.assertEqual(order(hits, [(2., b), (1.8, a)], 2), ["a", "b"])
        self.assertEqual(order(hits, [(2., b), (-.1, a)], 2), ["b", "a"])

    def test_installed_prefixes_and_evidence(self):
        for question, title in [
            ("How can I get the vendor error code from a database exception?", "SqlException.errorCode"),
            ("如何逐个迭代字符串中的 Unicode 码点？", "String.runes"),
            ("How can I compare two unsigned 32-bit integers and get their ordering?", "UInt32.compare"),
        ]:
            result = search(question, "--max-results", "5")
            self.assertEqual(result[0]["title"], title)
            self.assertTrue(any(t.startswith("operation-margin=") for t in result[0]["evidence"]))
            self.assertEqual(len(result), len({r["id"] for r in result}))
            for limit in (1, 2):
                page = search(question, "--max-results", str(limit))
                self.assertEqual([r["id"] for r in page], [r["id"] for r in result[:limit]])

    def test_preserve_scopes_and_examples(self):
        q = "How can I get the vendor error code from a database exception?"
        for flags in [("--domain", "language"), ("--kind", "api-type"), ("--all-terms",), ("--strategy", "rules")]:
            for row in search(q, *flags):
                self.assertFalse(any(t.startswith("operation-") for t in row.get("evidence", [])))
        self.assertFalse(search("std.collection.ArrayList.appendToMars"))
        sample = search("用 SHA256 对字节数组做摘要并打印十六进制，标准库和 stdx 需要哪些 import？")
        self.assertEqual(sample[0]["kind"], "example-leaf")

    def test_previous_secondary_hits_must_stay_in_the_first_two(self):
        floor = {"count": 2, "lower": [1, 2], "second": [2], "missed": []}
        rows = [dict(row=i, negative=False, rank=3) for i in (1, 2)]
        self.assertEqual(losses(rows, floor), [2])
        rows[1]["rank"] = 1
        self.assertEqual(losses(rows, floor), [])
        with self.assertRaises(ValueError):
            losses(rows, dict(floor, lower=[1]))


if __name__ == "__main__":
    unittest.main()
