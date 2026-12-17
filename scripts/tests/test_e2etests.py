"""Integrity checks for the versioned end-to-end AI Coding corpus."""

from __future__ import annotations

from pathlib import Path
import hashlib
import json
import sqlite3
import runpy
from unittest.mock import patch
from contextlib import closing
from tempfile import TemporaryDirectory
import subprocess
import sys
import unittest


PROJECT_ROOT = Path(__file__).resolve().parents[2]
E2E_ROOT = PROJECT_ROOT / "e2etests"


class EndToEndCorpusTests(unittest.TestCase):
    def test_corpus_integrity(self) -> None:
        result = subprocess.run(
            [sys.executable, str(E2E_ROOT / "validate.py")],
            cwd=PROJECT_ROOT,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("PASS tasks=61", result.stdout)

    def test_mapped_knowledge_is_available(self) -> None:
        db = PROJECT_ROOT / ".agents/skills/cangjie-coding/references/knowledge.sqlite3"
        with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as conn:
            for path in E2E_ROOT.glob("*/case.json"):
                for doc in json.loads(path.read_text(encoding="utf-8"))["knowledge"]:
                    with self.subTest(task=path.parent.name, doc=doc):
                        row = conn.execute("SELECT availability FROM documents WHERE id=?", (doc,)).fetchone()
                        self.assertIsNotNone(row)
                        self.assertNotEqual(row[0], "quarantined")

    def test_corpus_rejects_test_drift(self) -> None:
        import shutil
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / "tasks"
            shutil.copytree(E2E_ROOT, root)
            test = root / "safe_fields/safe_fields_test.cj"
            test.write_bytes(test.read_bytes() + b"// silent edit\n")
            result = subprocess.run([sys.executable, root / "validate.py"], capture_output=True, text=True)
            self.assertEqual(result.returncode, 1)
            self.assertIn("task inputs changed: safe_fields", result.stderr)

    def test_comparison_rejects_protocol_drift_and_keeps_failures(self) -> None:
        module = runpy.run_path(str(E2E_ROOT / "compare.py"))
        compare = module["compare"]
        info = {"claude": "cli", "compiler": "sdk", "cjpm": "pm", "model": "model", "cases": {"x": "a"},
                "prompt": "prompt", "repeat": 1, "jobs": 1, "harness": {}, "stdx_zip": None}
        row = dict.fromkeys(module["COUNTERS"], 0)
        row.update(task="x", repetition=1, task_sha256="a", tokens={"input_tokens": 1}, total=1, tools={},
                   passed=False, accepted=False, status="no_result", exit="timeout", models=[], referenced=[])
        with TemporaryDirectory() as tmp:
            a, b = Path(tmp) / "a", Path(tmp) / "b"
            for folder in (a, b):
                folder.mkdir()
                (folder / "run.json").write_text(json.dumps(dict(info, skill=folder.name)), encoding="utf-8")
                (folder / "x-1.json").write_text(json.dumps(row), encoding="utf-8")
            result = compare([a], [b])
            self.assertEqual(result["after"]["summary"]["passed"], 0)
            self.assertEqual(result["after"]["summary"]["trials"], 1)
            (b / "run.json").write_text(json.dumps(dict(info, skill="b", prompt="changed")), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "incompatible protocol"):
                compare([a], [b])
            (b / "x-1.json").unlink()
            with self.assertRaisesRegex(ValueError, "missing or extra trials"):
                compare([a], [b])

    def test_retained_case_guards_before_compilation(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "src").mkdir()
            for name, body, message in [
                ("json_config", "package json_config", "missing required import"),
                ("metric_book_fix", "package metric_book_fix\nfunc assertEqual() {}", "replace assertion"),
            ]:
                test = name + "_test.cj"
                (root / "src" / test).write_bytes((E2E_ROOT / name / test).read_bytes())
                (root / "src/main.cj").write_text(body, encoding="utf-8")
                with patch.object(sys, "path", [str(E2E_ROOT), *sys.path]), patch.object(sys, "dont_write_bytecode", True):
                    copy_sources = runpy.run_path(str(E2E_ROOT / "accept_cli.py"))["sources"]
                dest = root / "trial"
                (dest / "src").mkdir(parents=True, exist_ok=True)
                (dest / "src/main.cj").touch()
                with self.assertRaisesRegex(ValueError, message):
                    copy_sources(E2E_ROOT / name, root, dest)
                (root / "src" / test).unlink()

    def test_repository_task_mirror_when_available(self) -> None:
        source = PROJECT_ROOT.parents[1] / ".task"
        if not source.is_dir():
            self.skipTest("standalone project checkout has no repository-root .task")

        def inventory(root: Path) -> dict[str, str]:
            return {
                path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
                for path in root.rglob("*")
                if path.is_file()
            }

        self.assertEqual(inventory(source), inventory(E2E_ROOT))


if __name__ == "__main__":
    unittest.main()
