"""Regression tests for copy-only migration, edit integrity and source drift."""

from contextlib import closing, ExitStack
from pathlib import Path, PurePosixPath
import shutil
import sqlite3
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from maintenance import revisions
import knowledge


class EditorialTests(unittest.TestCase):
    def test_complete_inventory_can_be_previewed_without_edits(self):
        with closing(knowledge.connect()) as db:
            for row in db.execute("SELECT * FROM documents WHERE availability='documented'"):
                fields = {k: row[k] for k in revisions.EDITABLE}
                with self.subTest(doc=row["id"]):
                    result = knowledge.prepare_edit(db, row, **fields, reason="复查")
                    self.assertEqual(result[:3], tuple(fields.values()))

    def test_code_and_operator_examples_are_not_navigation(self):
        text = (
            "[甲](../b.md#heading)\n`[test](no.md)`\n## func \\[](Int64)\n~~~~cj\n[a](wrong.md)\n~~~~"
        )
        self.assertEqual(
            knowledge.local_targets(PurePosixPath("a/a.md"), text), [PurePosixPath("b.md")]
        )

    def test_preview_rejects_corrupted_metadata_or_links(self):
        with closing(knowledge.connect()) as db:
            row = db.execute(
                "SELECT * FROM documents WHERE id='std.collection.class.arraylist.add'"
            ).fetchone()
            original = row["body"]
            for bad in (
                original.replace("parent=", "other="),
                original + "\n~~~cj",
                original + "\n[错误链接](bad.md)",
                original.replace("role=signature", ""),
                original + "\n[错误路径](%2fetc%2fno.md)",
            ):
                with self.assertRaises(ValueError):
                    knowledge.prepare_edit(
                        db, row, title=row["title"], summary=row["summary"], body=bad, reason="测试"
                    )

    def test_versioned_manifests_and_corrected_rules(self):
        with closing(knowledge.connect()) as db:
            import re

            for row in db.execute("SELECT * FROM documents"):
                text = row["body"] + "\n" + row["summary"]
                for version in re.findall(r'cjc-version\s*=\s*"([^"]+)"', text):
                    self.assertEqual(version, "1.0.6", row["id"])
                self.assertNotIn("./build/README.md", text, row["id"])
                self.assertNotRegex(text, r"step 0 && start|@(?:Assert|Expect)customAssertion")
                self.assertEqual(row["body"].splitlines()[1], "# " + row["title"], row["id"])
            data = dict(db.execute("SELECT id,body FROM documents"))
            self.assertIn("unsafe func rawData()", data["language.string.13-转换.13-1-转为字节数组"])
            self.assertIn("where T <: Animal", data["language.generic.7-泛型约束.7-4-类约束"])
            self.assertNotIn(
                "func returns()", data["std.unittest.mock.class.getteractionselector.returns"]
            )
            self.assertIn(
                "func returns()", data["std.unittest.mock.class.methodactionselector.returns"]
            )


class TransferTests(unittest.TestCase):
    key = "std.collection.class.arraylist.reverse"

    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        root = Path(self.stack.enter_context(tempfile.TemporaryDirectory()))
        self.local, self.target, self.output = (
            root / f"{k}.db" for k in ("local", "incoming", "merged")
        )
        for dest in (self.local, self.target):
            shutil.copyfile(knowledge.DEFAULT_DB, dest)
        self.edit(self.local, "editorialannotation")

    def edit(self, path, annotation, field="summary"):
        with closing(knowledge.connect(path, writable=True)) as db:
            row = db.execute("SELECT * FROM documents WHERE id=?", (self.key,)).fetchone()
            fields = {k: row[k] for k in revisions.EDITABLE}
            fields[field] += "\n" + annotation
            knowledge.update_document(db, self.key, **fields, revision=row["revision"], reason="校对")

    def plan(self):
        base, local, target = (
            revisions.Snapshot.open(p, self.stack)
            for p in (knowledge.DEFAULT_DB, self.local, self.target)
        )
        rows, updates = revisions.describe(base, local, target, [self.key], True)
        return rows[0], updates, target

    def test_cross_version_transfer_into_new_copy(self):
        self.edit(self.target, "upstreamannotation", "body")
        with closing(sqlite3.connect(self.target)) as db, db:
            db.execute("UPDATE meta SET value='1.0.7' WHERE key='cangjie_version'")
        original = self.target.read_bytes()
        with self.assertRaises(ValueError):
            knowledge.connect(self.target)
        row, edits, target = self.plan()
        self.assertEqual(row["status"], "ready")
        self.assertIn("summary", row["diff"])
        revisions.stage(target, edits, self.output, "继承本地校对")
        self.assertEqual(self.target.read_bytes(), original)
        with self.assertRaises(FileExistsError):
            revisions.stage(target, edits, self.output, "不应覆盖")
        with closing(knowledge.connect(self.output, expected_version="1.0.7")) as db:
            knowledge.check(db)
            merged = db.execute("SELECT * FROM documents WHERE id=?", (self.key,)).fetchone()
            self.assertIn("upstreamannotation", merged["body"])
            self.assertIn("editorialannotation", merged["summary"])
            self.assertTrue(
                db.execute("SELECT 1 FROM search WHERE search MATCH 'editorialannotation'").fetchone()
            )

    def test_revision_conflicts_require_manual_resolution(self):
        self.edit(self.target, "changed")
        row, edits, _ = self.plan()
        self.assertEqual((row["status"], edits), ("conflict", {}))

    def test_changed_evidence_blocks_automatic_merge(self):
        with closing(sqlite3.connect(self.target)) as db, db:
            db.execute("UPDATE evidence SET excerpt_hash='changed' WHERE doc_id=?", (self.key,))
        row, edits, _ = self.plan()
        self.assertIn("evidence", row["upstream"])
        self.assertEqual((row["status"], edits), ("conflict", {}))

    def test_unreviewed_title_normalization_is_not_silently_applied(self):
        with closing(sqlite3.connect(self.local)) as db, db:
            db.execute("UPDATE documents SET title='Lost heading' WHERE id=?", (self.key,))
            db.row_factory = sqlite3.Row
            # Simulate another importer that emitted an inconsistent title with a valid index.
            knowledge.rebuild(db)
        row, edits, _ = self.plan()
        self.assertEqual((row["status"], edits), ("conflict", {}))
        self.assertIn("标题", row["reason"])

    def test_new_release_rejects_version_specific_text(self):
        self.edit(self.local, "只适用于 1.0.6")
        with closing(sqlite3.connect(self.target)) as db, db:
            db.execute("UPDATE meta SET value='1.2.1' WHERE key='cangjie_version'")
        row, edits, _ = self.plan()
        self.assertEqual((row["status"], edits), ("conflict", {}))
        self.assertIn("version-sensitive", row["reason"])

    def test_applied_change_is_idempotent(self):
        self.edit(self.target, "editorialannotation")
        row, edits, _ = self.plan()
        self.assertEqual((row["status"], edits), ("already_applied", {}))
