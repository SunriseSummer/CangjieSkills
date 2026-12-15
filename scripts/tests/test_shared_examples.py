"""A shared run example can be changed intentionally but cannot silently diverge."""
from contextlib import closing
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "validation"))
import shared_examples as shared
import knowledge

KEY = "api.int64.read-big-endian.run"
MIRROR = "examples.binary.big-endian." + KEY


def read(db):
    return shared.index(db.execute("SELECT * FROM documents WHERE id IN (?, ?)",
                                   ("std.binary.interface.bigendianorder.readbigendian.readbigendian-b1aef06ca7",
                                    "examples.binary.big-endian")))


def change(db, example, old, new):
    row = example.row
    if old not in row["body"]:
        raise AssertionError(old)
    return knowledge.update_document(db, row["id"], revision=row["revision"], title=row["title"],
                                     summary=row["summary"], body=row["body"].replace(old, new, 1),
                                     reason="测试修订")


class SharedExampleTests(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.path = Path(root.name) / "test.sqlite3"
        shutil.copyfile(knowledge.DEFAULT_DB, self.path)
        self.db = knowledge.connect(self.path, writable=True)
        self.addCleanup(self.db.close)

    def cli(self, *args):
        return subprocess.run([sys.executable, shared.__file__, "--db", self.path, *args],
                              capture_output=True, text=True, encoding="utf-8", timeout=30)

    def test_complete_registry_and_unique_ids(self):
        pairs = shared.pairs()
        self.assertGreaterEqual(len(pairs), 53)
        self.assertEqual(pairs[KEY], MIRROR)
        items = shared.index(self.db.execute("SELECT * FROM documents"))
        self.assertEqual(shared.audit(items, pairs), [])
        path = self.path.with_suffix(".json")
        pair = {"primary": KEY, "example": MIRROR}
        path.write_text(json.dumps({"schema": 1, "pairs": [pair, pair]}), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "重复"):
            shared.pairs(path)

    def test_preview_sync_and_newer_target_rejected(self):
        items = read(self.db)
        src, dst = items[KEY], items[MIRROR]
        src_rev = change(self.db, src, 'println("buffer too small")', 'println("short buffer")')
        dst_rev = dst.row["revision"]
        args = ["--from-id", KEY]
        preview = self.cli(*args)
        self.assertEqual(preview.returncode, 0, preview.stderr)
        self.assertIn("short buffer", preview.stdout)
        self.assertEqual(read(self.db)[MIRROR].row["body"], dst.row["body"])
        commit = [*args, "--apply", "--source-revision", str(src_rev),
                  "--target-revision", str(dst_rev), "--reason", "更新示例"]
        applied = self.cli(*commit)
        self.assertEqual(applied.returncode, 0, applied.stderr)
        self.assertNotEqual(self.cli(*commit).returncode, 0)
        updated = read(self.db)
        self.assertFalse(shared.differences(updated[KEY], updated[MIRROR]))
        self.assertEqual(updated[MIRROR].row["revision"], dst_rev + 1)
        self.assertEqual(updated[MIRROR].row["body"],
                         dst.row["body"].replace('println("buffer too small")', 'println("short buffer")'))
        self.assertEqual(self.db.execute("SELECT body FROM history WHERE doc_id=? AND revision=?",
                                         (dst.row["id"], dst_rev)).fetchone()[0], dst.row["body"])
        knowledge.check(self.db)

    def test_output_and_capability_changes_are_audited_and_bidirectional(self):
        dst = read(self.db)[MIRROR]
        change(self.db, dst, "timeout=20s", "timeout=20s requires=network")
        change(self.db, read(self.db)[MIRROR], "stream=stdout match=exact", "stream=stderr match=contains")
        change(self.db, read(self.db)[MIRROR], "\n258\n", "\n259\n")
        items = read(self.db)
        errors = shared.audit(items, {KEY: MIRROR})
        for message in ("能力声明", "匹配规则", "预期输出"):
            self.assertIn(message, errors[0])
        src, target = items[MIRROR], items[KEY]
        body = shared.synchronize(src, target)
        shared.apply(self.db, src, target, body, "以场景示例为准")
        self.assertEqual(shared.audit(read(self.db), {KEY: MIRROR}), [])

    def test_source_changed_after_preview_aborts_transaction(self):
        dst = read(self.db)[MIRROR]
        change(self.db, dst, "timeout=20s", "timeout=25s")
        items = read(self.db)
        src, target = items[MIRROR], items[KEY]
        body = shared.synchronize(src, target)
        with closing(knowledge.connect(self.path, writable=True)) as other:
            change(other, src, "timeout=25s", "timeout=30s")
        with self.assertRaises(sqlite3.IntegrityError):
            shared.apply(self.db, src, target, body, "旧预览")
        self.assertEqual(read(self.db)[KEY].row["revision"], target.row["revision"])
        knowledge.check(self.db)

    def test_unregistered_new_duplicate_and_missing_example(self):
        items = read(self.db)
        self.assertTrue(shared.audit(items, {}))
        items["third"] = items[KEY]
        self.assertIn("third", shared.audit(items, {KEY: MIRROR})[0])
        del items[KEY]
        self.assertIn("缺失", shared.audit(items, {KEY: MIRROR})[0])

    def test_apply_needs_reason_and_both_revisions(self):
        self.assertEqual(self.cli("--from-id", KEY, "--apply").returncode, 2)
        self.assertNotEqual(self.cli("--from-id", "unknown").returncode, 0)


if __name__ == "__main__":
    unittest.main()
