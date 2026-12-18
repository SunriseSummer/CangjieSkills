"""Cross-check batched contracts, safe tracing and regression evidence."""
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "scripts/evaluation"))
import sweep
from doc_search.models import Hit
from doc_search.output import batch_match_payload, print_manifest
from maintenance.retrieval_guard import losses, validate_ranks


class ContractTests(unittest.TestCase):
    def test_sweep_moves_results_with_reworded_questions_and_locks_both_inventories(self):
        rows = [dict(category="excerpts", domain="std", query=q, relevant=[p])
                for q, p in [("a", "first"), ("b", "second")]]
        previous = [rows[1], dict(rows[0], query="c")]
        history = dict(inventory_sha256=sweep.digest(previous), non_first=[[2, 2]])
        floor = dict(inventory_sha256=sweep.digest(rows), non_first=[[1, 2]], v3_queries={"1": "c"})
        sweep.check_history(floor, rows, floor, history)
        with self.assertRaisesRegex(ValueError, "inputs changed"):
            sweep.check_history(floor, rows, dict(floor, v3_queries={"1": "wrong"}), history)
        with self.assertRaisesRegex(ValueError, "inputs changed"):
            sweep.check_history(floor, [dict(rows[0], relevant=["other"]), rows[1]], floor, history)
        with self.assertRaisesRegex(ValueError, "lost first"):
            sweep.check_history(dict(floor, non_first=[[1, None]]), rows, floor, history)

    def test_extra_excerpts_must_match_the_new_floor_and_every_old_row(self):
        old = dict(category="excerpts", domain="std", query="b", relevant=["target"])
        rows = [dict(old, query="a", relevant=["extra"]), old]
        history = dict(inventory_sha256=sweep.digest([old]), non_first=[])
        floor = dict(inventory_sha256=sweep.digest(rows), non_first=[], added_excerpts=[1])
        sweep.check_history(floor, rows, floor, history)
        for indices in ([2], [], [0], [1, 2], [True]):
            with self.subTest(indices=indices), self.assertRaises(ValueError):
                sweep.check_history(floor, rows, dict(floor, added_excerpts=indices), history)
        with self.assertRaisesRegex(ValueError, "lost first"):
            sweep.check_history(dict(floor, non_first=[[1, 2]]), rows, floor, history)

    def test_batch_shares_each_contract_only_with_equivalent_evidence(self):
        # More signatures than both rendering budgets. Coverage picks different subsets.
        record = {"kind": "api-member", "id": "sample", "title": "sample", "path": "sample.md",
                  "summary": "Two argument families.", "signatures": [
                      f"sample(value: {name}): Unit" for name in ("UInt8", "Float64", *[f"T{i}" for i in range(10)])
                  ]}
        small = Hit(1, record, ("uint8",))
        wide = Hit(1, record, ("float64",))
        groups = [("small", [], [small]), ("wide", [], [wide]), ("again", [], [wide])]
        a, b, c = [row["results"][0] for row in batch_match_payload(groups)]
        self.assertIn("UInt8", a["signatures"][0])
        self.assertIn("Float64", b["signatures"][0])
        self.assertEqual("wide", c["reused_from_query"])
        output = io.StringIO()
        seen = {}
        with redirect_stdout(output):
            for q, _, hits in groups:
                print_manifest(hits, q, [], seen)
        self.assertEqual(output.getvalue().count("Float64"), 1)
        self.assertEqual(output.getvalue().count("UInt8"), 1)

    def test_quoted_keyword_case_survives_identifier_folding(self):
        cmd = [sys.executable, "-I", "-B", str(ROOT / "scripts/search_docs.py"), "--json"]
        for word in ("this", "This"):
            cmd += ["--query", f"std.ast.TokenKind 构造一个表示 {word} 的枚举实例"]
        reply = json.loads(subprocess.check_output(cmd, timeout=30))
        self.assertEqual([x["results"][0]["title"] for x in reply["queries"]],
                         ["TokenKind.THIS", "TokenKind.THISTYPE"])

    def test_trace_alias_must_not_modify_the_database(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "copy.db"
            alias = Path(tmp) / "log"
            db.write_bytes(b"read only")
            alias.hardlink_to(db)
            result = subprocess.run([sys.executable, "-I", "-B", ROOT / "scripts/search_docs.py",
                                     "--trace-file", alias, "--db", db, "--query", "File"],
                                    capture_output=True, text=True, timeout=30)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("must not refer to the knowledge database", result.stderr)
            self.assertEqual(db.read_bytes(), b"read only")

    def test_quarantine_and_explanations_are_not_lost(self):
        hit = Hit(1, {"kind": "api-member", "id": "member", "path": "x", "availability": "quarantined",
                     "signature": "notCallable()", "provenance": "reference"}, (), evidence=("shape",))
        groups = [(q, [], [hit]) for q in ("a", "b")]
        for group in batch_match_payload(groups):
            row = group["results"][0]
            self.assertEqual(row["availability"], "quarantined")
            self.assertNotIn("signature", row)
            self.assertNotIn("ordinary_use_ready", row)
        for explain in (False, True):
            with redirect_stdout(io.StringIO()) as text:
                print_manifest([hit], "x", [], explain=explain)
            self.assertIn("quarantined", text.getvalue())
            self.assertNotIn("notCallable", text.getvalue())
            self.assertEqual("shape" in text.getvalue(), explain)

    def test_rank_must_follow_returned_paths_and_frozen_labels(self):
        labels = [{"relevant": ["answer"]}]
        row = dict(paths=["other", "answer"], rank=2, negative=False)
        validate_ranks([row], labels)
        for change in (dict(rank=1), dict(negative=True), dict(paths=[]),
                       dict(paths=["other", "answer", "answer"]), dict(paths=list("abcdef"))):
            with self.subTest(change=change), self.assertRaises(ValueError):
                validate_ranks([{**row, **change}], labels)

    def test_floor_protects_new_hits_and_empty_answers_individually(self):
        floor = {"count": 4, "lower": [2], "missed": [3]}
        rows = [{"row": i, "negative": i == 4, "rank": n, "paths": ["any"] if n else []}
                for i, n in enumerate((1, 5, None, None), 1)]
        self.assertEqual(losses(rows, floor), [])
        rows[0]["rank"], rows[1]["rank"], rows[2]["rank"] = 2, None, 1
        rows[3]["paths"].append("unexpected")
        self.assertEqual(losses(rows, floor), [1, 2, 4])
        with self.assertRaises(ValueError):
            losses(rows[:-1], floor)
        with self.assertRaises(ValueError):
            losses(rows[::-1], floor)
