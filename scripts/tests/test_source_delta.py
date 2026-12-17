"""Offline source comparisons on tiny independent snapshots."""
from contextlib import closing
import importlib.util
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

MAINTENANCE = Path(__file__).resolve().parents[1] / "maintenance"
sys.path.insert(0, str(MAINTENANCE))
HAS_PARSER = importlib.util.find_spec("lxml") is not None
if HAS_PARSER:
    import source_delta as delta


OVERVIEW = "sample/sample_package_overview.md"
API = "sample/sample_package_api/functions.md"
DOC = "libs/std/sample/sample_package_api/classes.html"


def declaration(name, arg, result, prose, suffix=""):
    return (f"## func {name}({arg}){suffix}\n\n```cangjie\n"
            f"public func {name}(input: {arg}): {result}\n```\n\n{prose}\n\n")


OLD = (
    "# Functions\n"
    + declaration("lookup", "String", "Int64", "返回下标。")
    + declaration("lookup", "Int64", "Int64", "返回下标。")
    + declaration("older", "String", "String", "旧入口。", " (deprecated)")
    + declaration("gone", "String", "Bool", "移除。")
)

NEW = (
    "# Functions\n"
    + declaration("lookup", "Int64", "Int64", "返回从零开始的下标。")
    + declaration("lookup", "String", "UInt64", "返回下标。")
    + declaration("older", "String", "String", "旧入口。")
    + declaration("added", "Bool", "Bool", "新增。")
)


@unittest.skipUnless(HAS_PARSER, "optional offline import dependency: lxml")
class SourceDeltaTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.old = self.root / "baseline"
        self.new = self.root / "candidate"
        self.database = self.root / "sample.db"
        self.page = self.new / "extension/docs" / API
        self.html = self.new / "docs" / DOC
        inputs = {
            "docs/guide.html": "<main><h1>指南</h1></main>",
            "docs/libs/std/sample/sample_package_overview.html": "<main><h1>std.sample</h1></main>",
            "docs/" + DOC: '<main><h1>Classes</h1><h2 id="entry">class Entry</h2></main>',
            "extension/docs/" + OVERVIEW: "# stdx.sample\n",
            "extension/docs/" + API: OLD,
        }
        for filename, text in inputs.items():
            path = self.old / filename
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        shutil.copytree(self.old, self.new)
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute("CREATE TABLE sources(url TEXT PRIMARY KEY, sha256 TEXT)")
            db.execute("CREATE TABLE evidence(doc_id TEXT, url TEXT, anchor TEXT)")
            for name, digest in delta.inventory(self.old).items():
                if name.startswith("docs/"):
                    url = delta.api106.STD + name.removeprefix("docs/")
                else:
                    url = delta.api106.STDX + name.removeprefix("extension/docs/")
                db.execute("INSERT INTO sources VALUES(?,?)", (url, digest))
            db.executemany("INSERT INTO evidence VALUES(?,?,?)", [
                ("member.string", delta.api106.STDX + API, "func-lookupstring"),
                ("member.number", delta.api106.STDX + API, "func-lookupint64"),
                ("type.entry", delta.api106.STD + DOC, "entry"),
                ("guide", delta.api106.STD + "guide.html", ""),
            ])

    def compare(self):
        return delta.compare(self.old, self.new, self.database)

    def cli(self, *args):
        return subprocess.run(
            [sys.executable, "-B", MAINTENANCE / "source_delta.py", self.old, self.new,
             "--db", self.database, *args],
            text=True, encoding="utf-8", capture_output=True, timeout=20,
        )

    def test_active_excerpts_require_exact_coverage(self):
        sections = delta.extract(self.old, delta.inventory(self.old))
        expected = delta.active_excerpts(sections)
        self.assertEqual(sum(expected.values()), 4)  # three overloads/functions and a type
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute("ALTER TABLE evidence ADD COLUMN relation TEXT")
            db.execute("ALTER TABLE evidence ADD COLUMN excerpt_hash TEXT")
            db.executemany("INSERT INTO evidence(url,anchor,excerpt_hash,relation) VALUES(?,?,?,'heading')",
                           expected.elements())
        self.assertEqual(delta.verify_evidence(self.database, sections), 4)
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute("UPDATE evidence SET excerpt_hash='stale' WHERE anchor='entry' AND relation='heading'")
        with self.assertRaisesRegex(ValueError, "missing=1, stale=1"):
            delta.verify_evidence(self.database, sections)

    def test_zero_change_is_read_only(self):
        before = self.database.read_bytes()
        result = self.cli("--check")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["sections"], [5, 5])
        self.assertEqual(self.compare()["declarations"], [])
        self.assertEqual(self.database.read_bytes(), before)

    def test_overloads_reordered_modified_and_restored(self):
        self.page.write_text(NEW, encoding="utf-8")
        self.html.write_text(
            '<main><h1>Classes</h1><h2 id="entry">class Entry (deprecated)</h2></main>',
            encoding="utf-8",
        )
        report = self.compare()
        self.assertEqual(report["summary"]["changed_sections"], 6)
        affected = {flag: row["review_ids"] for row in report["declarations"] for flag in row["changes"]}
        self.assertEqual(affected["signature"], ["member.string"])
        self.assertEqual(affected["prose"], ["member.number"])
        self.assertEqual(affected["deprecated"], ["type.entry"])
        self.assertTrue({"added", "removed", "restored"} <= affected.keys())
        self.assertEqual(report["review_ids"], ["member.number", "member.string", "type.entry"])

    def test_reordering_overloads_does_not_change_declarations(self):
        self.page.write_text("# Functions\n" + "".join("## " + s for s in reversed(OLD.split("## ")[1:])),
                             encoding="utf-8")
        result = self.compare()
        self.assertEqual(result["summary"]["file_changes"], {"changed": 1})
        self.assertEqual(result["declarations"], [])

    def test_deleted_guide_and_new_page(self):
        guide = self.new / "docs/guide.html"
        guide.rename(guide.with_name("moved.html"))
        report = self.root / "out/report.json"
        result = self.cli("--check", "--report", report)
        self.assertEqual(result.returncode, 1, result.stderr)
        data = json.loads(report.read_text(encoding="utf-8"))
        self.assertEqual(data["review_ids"], ["guide"])
        self.assertEqual(data["summary"]["file_changes"], {"added": 1, "removed": 1})
        self.assertEqual(self.cli("--report", report).returncode, 2)
        self.assertEqual(self.cli("--report", self.new / "x.json").returncode, 2)
        self.assertFalse((self.new / "x.json").exists())

    def test_invalid_baseline_and_unrecognized_page_fail_closed(self):
        self.page.write_text("# No API sections\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "without recognizable sections"):
            self.compare()
        (self.old / "docs/guide.html").unlink()
        with self.assertRaisesRegex(ValueError, "Baseline differs"):
            self.compare()

    def test_single_residual_overload_has_an_auditable_signature_change(self):
        self.page.write_text(OLD.replace("String", "Byte", 2), encoding="utf-8")
        result = self.compare()
        self.assertEqual(result["direct_review_ids"], ["member.string"])
        self.assertEqual(result["review_ids"], ["member.number", "member.string"])
        self.assertEqual(result["summary"]["changed_sections"], 1)
        self.assertEqual(result["declarations"][0]["changes"], ["signature", "heading", "location"])
        self.assertNotEqual(*result["inventories_sha256"])

    def test_ambiguous_overloads_remain_unpaired(self):
        self.page.write_text(
            "# Functions\n" + declaration("lookup", "Byte", "Byte", "字节。")
            + declaration("lookup", "Rune", "Rune", "字符。"), encoding="utf-8",
        )
        flags = self.compare()["summary"]["section_changes"]
        self.assertEqual(flags, {"removed": 4, "added": 2})


if __name__ == "__main__":
    unittest.main()
