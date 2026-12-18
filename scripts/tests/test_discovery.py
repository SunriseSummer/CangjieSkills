"""Exercise learned operation search, terse contracts and expansion of exact node IDs."""

import json
import math
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

from doc_search import discovery
from doc_search.backend import current_backend
from doc_search.catalog import build_catalog
from doc_search.discovery_model import WEIGHTS
from doc_search.expansion import expand_records
from maintenance import train_discovery, train_ranker

CLI = ROOT / ".agents/skills/cangjie-coding/scripts/search_docs.py"


def run_cli(*args):
    return subprocess.check_output([sys.executable, "-I", "-S", "-B", CLI, *args], text=True, timeout=30)


def labels(name):
    return json.loads((train_ranker.DATA / (name + ".json")).read_text(encoding="utf-8"))


class DiscoveryTests(unittest.TestCase):
    def test_training_boundaries(self):
        development = list(train_discovery.examples())
        texts = {r["query"].casefold() for r in development}
        targets = {p for r in development for p in r["relevant"]}
        added = {p for r in labels("discovery-dev106") for p in r["relevant"]}
        for name in ("challenge106", "maintenance106", "intent106", "bilingual106", "discovery106", "transfer106"):
            for r in labels(name):
                self.assertNotIn(r["query"].casefold(), texts)
                self.assertTrue(added.isdisjoint(r["relevant"]))
                if name in ("discovery106", "transfer106"):
                    self.assertTrue(targets.isdisjoint(r["relevant"]))
        first = {p for r in labels("discovery106") for p in r["relevant"]}
        self.assertTrue(all(first.isdisjoint(r["relevant"]) for r in labels("transfer106")))

    def test_vocabulary_and_finite_model(self):
        self.assertTrue(WEIGHTS and all(map(math.isfinite, WEIGHTS)))
        for entry in discovery.TERMS:
            self.assertGreater(len(entry.split()), 1)
            self.assertRegex(entry, r"^[a-z]+(?: [a-z一-鿿]+)+$")
        self.assertEqual(len(WEIGHTS), len(next(train_discovery.groups())[1][0]))

    def test_rank_before_truncation_and_operation_without_a_type(self):
        question = "How do I parse a token sequence as a type node?"
        args = ("--json", "--explain", "--query", question)
        records = json.loads(run_cli(*args, "--max-results", "5"))
        self.assertEqual(records[0]["id"], json.loads(run_cli(*args, "--max-results", "1"))[0]["id"])
        self.assertEqual(len(records), len({r["id"] for r in records}))
        self.assertIn("parseType", records[0]["title"])
        self.assertTrue(any(e.startswith("discovery-") for e in records[0]["evidence"]))
        for extra in [("--domain", "language"), ("--strategy", "rules"), ("--kind", "api-type"), ("--all-terms",)]:
            for hit in json.loads(run_cli(*args, *extra)):
                self.assertFalse(any(e.startswith("discovery-") for e in hit.get("evidence", [])))
        self.assertFalse(json.loads(run_cli("--json", "--query", "std.net.TcpSocket.sendToMars")))

    def test_member_inventory_is_explicit_and_compact(self):
        outline = run_cli("--query", "ArrayBlockingQueue", "--max-results", "1")
        self.assertIn("add(element: E, timeout: Duration): Bool", outline)
        self.assertIn("tryRemove(): Option<E>", outline)
        self.assertNotIn("直接成员", run_cli("--query", "ArrayBlockingQueue.add"))
        self.assertIn("直接成员名", run_cli("--query", "std.core.String"))
        self.assertNotIn("直接成员", run_cli("--query", "HashMap", "--domain", "language"))

    def test_scoped_loading_keeps_overlaps_and_alias_fallback(self):
        backend = current_backend()
        nodes = ["std.collection.class.arraylist", "std.collection.class.arraylist.add"]
        partial = build_catalog(backend.subtrees(nodes + nodes))
        full = build_catalog(backend.load_records())
        self.assertLess(len(partial.records), len(full.records))
        for view in ("leaves", "indexes"):
            def selected(catalog):
                return expand_records([catalog.by_id[n] for n in nodes], catalog, view)
            self.assertEqual(selected(partial), selected(full))
        self.assertIsNone(backend.subtrees([nodes[0], "ArrayList.add"]))
        args = ("--node", nodes[1], "--view", "leaves")
        text = run_cli(*args)
        original = json.loads(run_cli(*args, "--json"))["pages"][0]
        self.assertNotIn("<!-- cj-doc", text)
        self.assertIn(original["content"], run_cli(*args, "--explain"))
        self.assertIn("public func add", text)

    def test_http2_direction_and_defaults_match_the_offline_probe(self):
        for owner, direction, default in (("client", "响应", "UInt32.Max"), ("server", "请求", "8192")):
            for builder in (True, False):
                kind = "builder.maxheaderlistsize" if builder else ".prop-maxheaderlistsize"
                leaf, = current_backend().exact("stdx.net.http.class." + owner + kind)
                parent, = current_backend().exact(leaf["parent"])
                self.assertIn("设置" if builder else "读取", leaf["summary"])
                for word in (direction, default):
                    self.assertIn(word, leaf["summary"])
                for doc in (parent, leaf):
                    self.assertIn(leaf["summary"], current_backend().load_page_content(doc["path"]))


if __name__ == "__main__":
    unittest.main()
