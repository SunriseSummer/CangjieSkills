"""Test the additional adapters with frozen inputs, without a compiler or a live service."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
with patch.object(sys, "path", [str(ROOT / "e2etests"), *sys.path]), patch.object(sys, "dont_write_bytecode", True):
    import accept_case as gate
    import accept_cli
    import extended
    import projects
    import measure
    import protocol


class FullProjects(unittest.TestCase):
    def test_all_tasks_have_exactly_one_adapter(self):
        maintenance = {p.parent.name for p in gate.ROOT.glob("*/case.json")}
        bounded = maintenance | set(accept_cli.TESTS)
        others = set(projects.NAMES)
        self.assertEqual((len(bounded), len(others)), (22, 39))
        self.assertFalse(others & bounded)
        self.assertEqual(others | bounded, {p.parent.name for p in gate.ROOT.glob("*/task.md")})
        for name in others:
            task = gate.ROOT / name
            spec = protocol.specification(task)
            self.assertGreater(spec["tests"], 0)
            self.assertTrue(spec["editable"])
            for rel in spec["editable"]:
                self.assertFalse(rel.endswith(("_test.cj", "accept.py", "fixtures.cj")))
                self.assertFalse(Path(rel).is_absolute() or ".." in Path(rel).parts)
            if demo := extended.expected(task):
                extended.check_demo(task, demo + "\ncjpm run finished\n")
                with self.assertRaises(ValueError):
                    extended.check_demo(task, "extra\n" + demo + "\ncjpm run finished\n")

    def test_long_diagnostics_keep_the_first_assertion_and_final_status(self):
        passed = "    [ PASSED ] CASE: works\n" * 200
        failed = "    [ FAILED ] CASE: stable\n    Assert Failed: left != right\n"
        tail = "Summary: TOTAL: 401\n    FAILED: 1\nError: cjpm test failed"
        text = gate.diagnostic(passed + failed + passed + tail)
        self.assertLessEqual(len(text), 2500)
        self.assertIn(failed, text)
        self.assertTrue(text.endswith(tail))
        self.assertEqual(gate.diagnostic(failed), failed)
        self.assertIn("warning: unused", gate.diagnostic(passed + "warning: unused\n" + passed))

    def test_demo_diagnostics_include_late_differences_without_hiding_them(self):
        task = gate.ROOT / "notebook"
        demo = extended.expected(task)
        for actual, line, detail in (
                (demo.replace('"tutorial":1', '"tutorial":0'), 6, '"tutorial":0'),
                (demo + "connection closed\n", 7, "connection closed"),
                (demo[:-1], 6, r"\n")):
            with self.subTest(line=line, detail=detail), self.assertRaises(ValueError) as caught:
                extended.check_demo(task, actual + "\ncjpm run finished\n")
            message = str(caught.exception)
            self.assertIn(f"check demo output at line {line}, column ", message)
            self.assertIn(detail, message)
            self.assertNotIn("HTTPS server started", message)
        self.assertIn("line 2, column 2", extended.mismatch("a\n仓颉", "a\n仓库"))

    def test_cli_dispatches_every_project_once(self):
        all_tasks = {p.parent.name for p in gate.ROOT.glob("*/task.md")}
        for suite, expected in (("all", all_tasks), ("bounded", all_tasks - set(projects.NAMES))):
            with self.subTest(suite=suite), tempfile.TemporaryDirectory() as tmp:
                out = Path(tmp) / "run"
                argv = ["measure.py", "--suite", suite, "--out", str(out), "--skill", str(gate.DEFAULT_SKILL)]
                with (patch.object(sys, "argv", argv), patch.dict(os.environ, {"DEEPSEEK_API_KEY": "mock"}, clear=True),
                      patch.object(gate, "run", return_value="mock"),
                      patch.object(measure, "reproduce", return_value="mock"),
                      patch.object(measure, "measure", return_value=True) as run):
                    self.assertEqual(measure.main(), 0)
                manifest = json.loads((out / "run.json").read_text(encoding="utf-8"))
                self.assertEqual(set(manifest["cases"]), expected)
                self.assertCountEqual([(c.args[1], c.args[2]) for c in run.call_args_list],
                                      [(name, 1) for name in expected])

    def test_seed_overlays_only_declared_edits(self):
        task = gate.ROOT / "frame_decoder_fix"
        for edit in ("src/decoder.cj", "src/extra.cj", "src/" + projects.test_file(task).name, "cjpm.toml"):
            with self.subTest(edit=edit), tempfile.TemporaryDirectory() as tmp:
                project, clean = (Path(tmp) / s for s in ("project", "fresh"))
                projects.prepare(task, project, None, None)
                path = project / edit
                path.write_text("changed", encoding="utf-8")
                if edit == "src/decoder.cj":
                    projects.restore(task, project, clean, None, None)
                    self.assertEqual(projects.read(clean / edit), "changed")
                else:
                    with self.assertRaises(ValueError):
                        projects.restore(task, project, clean, None, None)

    def test_increment_exposes_policy_but_cannot_edit_frozen_sources(self):
        task = gate.ROOT / "auditor_incremental"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "project"
            projects.prepare(task, root, None, None)
            self.assertTrue((root / "core/src/policy/policy.cj").is_file())
            (root / "frozen/tests/policy_test.cj").write_bytes(b"")
            with self.assertRaisesRegex(ValueError, "frozen input changed"):
                projects.restore(task, root, Path(tmp) / "fresh", None, None)
