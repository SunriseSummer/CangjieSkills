"""Guard training boundaries, portable numbers and the installed retrieval cascade."""

import hashlib
import json
import math
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from maintenance import train_ranker, train_receiver
from doc_search import receiver, rerank
from doc_search.backend import current_backend
from doc_search.receiver_model import WEIGHTS

CLI = ROOT / ".agents/skills/cangjie-coding/scripts/search_docs.py"
QUESTION = "UdpSocket 如何获得已绑定的本地地址？"


def lookup(question, *args):
    # No installed packages, site hooks, writeable bytecode cache or PYTHONPATH.
    command = [sys.executable, "-I", "-S", "-B", CLI, "--query", question, "--explain", "--json", *args]
    return json.loads(subprocess.check_output(command, timeout=30))


class ReceiverTests(unittest.TestCase):
    def test_weights_and_original_tree_identity(self):
        self.assertEqual(len(WEIGHTS), 46)
        self.assertTrue(all(map(math.isfinite, WEIGHTS)))
        values = json.dumps(rerank.TREES, separators=(",", ":")).encode()
        self.assertEqual(
            hashlib.sha256(values).hexdigest(),
            "48a867e9443bc0e6bfcd95bcd63ade085ac1177ee21f9ba602cfd93a5f0c4fb3",
        )
        self.assertEqual(
            train_ranker.serialize(rerank.TREES),
            (ROOT / "scripts/doc_search/rank_model.py").read_text(encoding="utf-8"),
        )

    def test_training_boundary(self):
        data = train_ranker.DATA
        training = list(train_receiver.examples())
        queries = {r["query"].casefold() for r in training}
        fresh = json.loads((data / "receiver-dev106.json").read_text(encoding="utf-8"))
        targets = {p for row in fresh for p in row["relevant"]}
        self.assertEqual(len(targets), len(fresh))
        for name in ("challenge106", "maintenance106", "intent106", "bilingual106"):
            for case in json.loads((data / (name + ".json")).read_text(encoding="utf-8")):
                self.assertNotIn(case["query"].casefold(), queries)
                self.assertTrue(targets.isdisjoint(case["relevant"]))

    def test_paired_queries_use_unseen_receivers(self):
        rows = json.loads((train_ranker.DATA / "bilingual106.json").read_text(encoding="utf-8"))
        used = {name for group, _, _ in train_receiver.groups() for name in group}
        names = set()
        for zh, en in zip(rows[::2], rows[1::2], strict=True):
            self.assertEqual(zh["relevant"], en["relevant"])
            record, = current_backend().exact(zh["relevant"][0])
            owner, = current_backend().exact(record["parent"])
            name = owner["title"].split("<", 1)[0].split()[0]
            self.assertIn(name, zh["query"])
            self.assertIn(name, en["query"])
            self.assertNotIn(name, used | names)
            names.add(name)
        self.assertEqual(len(names), 64)

    def test_outside_alternative_and_reproducibility(self):
        # A single candidate must still beat the zero-score decision to defer.
        data = [([[1, 0], [0, 1]], [0]), ([[0, 1]], [])]
        for loss in ("pair", "hard", "softmax"):
            weights = train_receiver.fit(data, loss, epochs=8)
            self.assertGreater(weights[0], 0)
            self.assertLess(weights[1], 0)
            self.assertEqual(weights, train_receiver.fit(data, loss, epochs=8))
        with self.assertRaises(ValueError):
            receiver.score([1], WEIGHTS)
        with self.assertRaises(ValueError):
            train_receiver.serialize([float("nan")])

    def test_installed_expert_and_ablation(self):
        top = lookup(QUESTION, "--max-results", "1")[0]
        self.assertEqual(top["title"], "UdpSocket.localAddress")
        self.assertTrue(any(x.startswith("receiver-gap=") for x in top["evidence"]))
        self.assertNotIn("ordinary_use_ready", top)
        for extra in (("--strategy", "rules"), ("--domain", "language"), ("--kind", "guide-leaf"),
                      ("--strategy", "baseline"), ("--all-terms",)):
            for item in lookup(QUESTION, *extra):
                self.assertFalse(any(x.startswith("receiver-") for x in item.get("evidence", [])))
                if "--domain" in extra:
                    self.assertEqual(item["domain"], "language")
                if "--kind" in extra:
                    self.assertEqual(item["kind"], "guide-leaf")

    def test_type_and_explicit_member_have_distinct_contracts(self):
        self.assertEqual([r["id"] for r in lookup("HashMap")], ["std.collection.class.hashmap"])
        self.assertTrue(lookup("HashMap.get")[0]["ordinary_use_ready"])
        self.assertEqual(lookup("std.collection.HashMap.noSuchOperation"), [])
        self.assertEqual(lookup("获取 UdpSocket 的地址，用 std.invalid.UdpSocket.noSuchMethod"), [])

    def test_two_tools_and_an_environment_question(self):
        for prompt, expected in [
            ("用 cjpm 获取多文件工程的测试覆盖率", "tools/cjcov/"),
            ("Windows PowerShell 解压 SDK 后仍找不到 cjpm，怎么加载环境？", "tools/runtime/"),
            ("What is the command to format only test.cj with cjfmt?", "tools/cjfmt/"),
        ]:
            with self.subTest(query=prompt):
                self.assertTrue(lookup(prompt)[0]["path"].startswith(expected))


if __name__ == "__main__":
    unittest.main()
