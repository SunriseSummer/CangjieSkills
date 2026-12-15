"""Structural and behavioral checks for the portable reranker and scoped routes."""

import hashlib
import json
import math
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from doc_search import rerank
from maintenance import train_ranker

CLI = ROOT / ".agents/skills/cangjie-coding/scripts/search_docs.py"


def search(query, *extra):
    output = subprocess.check_output(
        [sys.executable, "-I", "-B", str(CLI), "--query", query, "--json", "--explain", *extra],
        timeout=30,
    )
    return json.loads(output)


class RerankTests(unittest.TestCase):
    def test_reserved_questions_are_not_training_inputs(self):
        reserved = ROOT / "scripts/tests/data/challenge106.json"
        self.assertEqual(
            hashlib.sha256(reserved.read_bytes()).hexdigest(),
            "7578bb695650b7c3bb69a81d3da2a03d80975c113f54de52f63b4cbff97a4e88",
        )
        examples = list(train_ranker.examples())
        active = {r["query"].casefold() for r in examples}
        targets = {i for r in examples for i in r["relevant"]}
        for sample in json.loads(reserved.read_text(encoding="utf-8")):
            self.assertNotIn(sample["query"].casefold(), active)
            self.assertTrue(targets.isdisjoint(sample["relevant"]))

    def test_tree_offsets_and_finite_scores(self):
        def walk(tree, pos, depth):
            self.assertLessEqual(depth, 5)
            feature = tree[pos]
            self.assertIs(type(feature), int)
            self.assertTrue(math.isfinite(tree[pos + 1]))
            if feature == -1:
                return pos + 2
            self.assertIn(feature, range(67))
            right = walk(tree, pos + 3, depth + 1)
            self.assertEqual(pos + tree[pos + 2], right)
            return walk(tree, right, depth + 1)

        self.assertEqual(len(rerank.TREES), 128)
        for tree in rerank.TREES:
            self.assertEqual(walk(tree, 0, 0), len(tree))
        self.assertNotEqual(rerank.predict([0] * 67), rerank.predict([1] * 67))

    def test_qualified_and_quoted(self):
        cases = [
            (
                "std.collection.ArrayList.add 的声明是什么？",
                "std.collection.class.arraylist.add",
                "qualified-declaration",
            ),
            (
                "std.ast.TokenKind 中构造一个表示 Java String 字面量的枚举实例。",
                "std.ast.enum.tokenkind.value-jstring_literal",
                "receiver-and-quote",
            ),
        ]
        for query, wanted, evidence in cases:
            with self.subTest(query=query):
                hits = search(query, "--domain", "std")
                self.assertEqual([r["id"] for r in hits], [wanted])
                self.assertIn(evidence, hits[0]["evidence"])
                self.assertFalse(
                    any(h["domain"] != "language" for h in search(query, "--domain", "language"))
                )

    def test_unsupported_requirements_are_not_relaxed(self):
        for query in (
            "std.regex.Regex 的 backtrackLimit 构造参数默认值是多少？",
            "std.collection.HashMap.notARealOperation",
            "Rust tokio await",
        ):
            with self.subTest(query=query):
                self.assertEqual(search(query), [])

    def test_rules_ablation_uses_no_model(self):
        q = "怎么从字符串获取 UTF-8 字节？"
        for strategy in ("rules", "hybrid"):
            hits = search(q, "--strategy", strategy)
            self.assertTrue(hits)
            signals = hits[0]["evidence"]
            self.assertEqual(any(s.startswith("tree-margin=") for s in signals), strategy == "hybrid")


if __name__ == "__main__":
    unittest.main()
