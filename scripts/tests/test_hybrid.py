"""Black-box tests for SQLite-only retrieval, editing and answer boundaries."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))
from knowledge import DEFAULT_DB, connect, update_document  # noqa: E402


def run(*args, check=True):
    return subprocess.run(
        [sys.executable, SCRIPTS / "search_docs.py", "--json", *args],
        capture_output=True, text=True, encoding="utf-8", check=check, timeout=30,
    )


def search(*args):
    return json.loads(run(*args).stdout)


class HybridTests(unittest.TestCase):
    def test_batch_mixes_identifiers_chinese_and_operators(self):
        queries = {
            "HashMap怎么遍历": "language.collections.hashmap.7-遍历",
            "ArrayList 如何倒序": "std.collection.class.arraylist.reverse",
            "??": "language.option.5-解构方式.5-2-coalescing-操作符",
            "?.": "language.option.5-解构方式.5-3-问号操作符",
            "String.fromUtf8(数据) 失败会怎么样": "std.core.struct.string.fromutf8",
        }
        result = search(*(part for q in queries for part in ("--query", q)), "--explain")
        self.assertEqual(list(queries), [row["query"] for row in result["queries"]])
        for row in result["queries"]:
            with self.subTest(query=row["query"]):
                first = row["results"][0]
                self.assertEqual(first["id"], queries[row["query"]])
                self.assertTrue(first["evidence"])
                self.assertTrue(first["provenance"])
                self.assertGreaterEqual(first["revision"], 1)

    def test_invalid_queries_do_not_destroy_batch_or_run_fts_syntax(self):
        result = search(
            "--query", "🎂", "--query", "ArrayList.definitelyNoSuchMethodX999",
            "--query", '" ) OR * NOT ( :', "--query", "ArrayList.reverse",
            "--query", "ArrayList.reverse", "--max-results", "1",
        )["queries"]
        self.assertFalse(result[0]["results"])
        self.assertFalse(result[1]["results"])
        self.assertEqual(result[3]["results"][0]["id"], "std.collection.class.arraylist.reverse")
        self.assertEqual(result[3]["results"][0]["path"], result[4]["results"][0]["path"])
        self.assertEqual(result[4]["results"][0]["reused_from_query"], result[3]["query"])

    def test_leaf_question_does_not_expand_siblings(self):
        result = search("--query", "ArrayList 如何倒序", "--view", "leaves")
        self.assertEqual(result["stats"]["pages"], 1)
        page = result["pages"][0]
        self.assertIn("reverse()", page["content"])
        self.assertTrue(page["provenance"])

    def test_alias_does_not_certify_an_invented_declaration(self):
        results = search("ArrayList append", "--domain", "std")
        item = next(r for r in results if r["id"] == "std.collection.class.arraylist.add")
        self.assertNotIn("ordinary_use_ready", item)
        self.assertTrue(all("append" not in signature for signature in item["signatures"]))

    def test_scoring_modes_share_filters(self):
        for mode in ("baseline", "hybrid"):
            results = search(
                "ArrayList.reverse", "--domain", "std", "--kind", "api-member",
                "--strategy", mode, "--all-terms", "--max-results", "1",
            )
            self.assertEqual(results[0]["id"], "std.collection.class.arraylist.reverse")
            self.assertEqual(results[0]["domain"], "std")
            self.assertEqual(results[0]["kind"], "api-member")

    def test_limits_and_missing_database_fail_cleanly(self):
        for args in ((), ("x" * 2001,), ("--db", "/__missing_cj_db__", "String")):
            result = run(*args, check=False)
            self.assertNotEqual(result.returncode, 0)
            self.assertNotIn("Traceback", result.stderr)

    def test_edits_replace_body_tokens_in_same_transaction(self):
        import sqlite3

        with tempfile.TemporaryDirectory() as temp:
            # Windows forbids literal '?' in filenames. Exercise URI escaping with a literal percent sequence.
            path = Path(temp, "测试 %3F #.sqlite3" if sys.platform == "win32" else "测试 ? #.sqlite3")
            with closing(connect()) as source, closing(sqlite3.connect(path)) as dest:
                source.backup(dest)
            doc = "std.collection.class.arraylist.reverse"
            marker = "ExampleUniqueKnowledgeProbe5142"
            with closing(connect(path, writable=True)) as db:
                record = db.execute("SELECT * FROM documents WHERE id=?", (doc,)).fetchone()
                options = dict(title=record["title"], summary=record["summary"], reason="test")
                revision = update_document(
                    db, doc, revision=record["revision"],
                    body=record["body"] + "\n" + marker, **options,
                )
                fresh = search(marker, "--db", path)
                self.assertEqual(fresh[0]["id"], doc)
                self.assertEqual(fresh[0]["revision"], revision)
                update_document(db, doc, revision=revision, body=record["body"], **options)
                self.assertEqual(search(marker, "--db", path), [])
            guard = run("--db", path, "--trace-file", path, "String", check=False)
            self.assertIn("trace-file", guard.stderr)
            self.assertEqual(search(marker, "--db", DEFAULT_DB), [])


if __name__ == "__main__":
    unittest.main()
