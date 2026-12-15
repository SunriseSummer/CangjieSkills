"""Regression tests for the rule checks. These never invoke a compiler."""
from contextlib import closing
from pathlib import Path
import shutil
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

import run


class LanguageRunnerTests(unittest.TestCase):
    def test_drift_is_detected_before_launch(self):
        with tempfile.TemporaryDirectory() as tmp:
            copy = Path(tmp) / "review.db"
            shutil.copyfile(run.DATABASE, copy)
            case = run.inventory()[0]
            doc = case.documents[0]
            with closing(sqlite3.connect(copy)) as db, db:
                db.execute("UPDATE documents SET summary=summary || ' changed' WHERE id=?", (doc,))
            with patch.object(run.sys, "argv", ["run.py", "--db", str(copy)]), patch.object(run, "execute") as tool:
                with self.assertRaisesRegex(ValueError, "review changes") as err:
                    run.main()
                self.assertIn(doc, str(err.exception))
                tool.assert_not_called()

    def test_missing_markers_cannot_pass(self):
        suite = next(case for case in run.inventory() if case.mode == "run")
        incomplete = "\n".join(suite.expected[:-1])
        with patch.object(run, "execute", side_effect=["", incomplete]):
            result = suite.result()
        self.assertEqual(result["status"], "FAIL")
        self.assertIn("expected markers", result["error"])

    def test_wrong_cause_of_failure_is_not_a_successful_rejection(self):
        case = next(case for case in run.inventory() if case.mode == "reject")
        with patch.object(run, "execute", return_value=f"error: missing import at {case.name}.cj"):
            self.assertEqual(case.result()["status"], "FAIL")

    def test_declared_rejections_cannot_compile_successfully(self):
        case = next(case for case in run.inventory() if case.mode == "reject")
        # execute() validates the exit status and the case validates the diagnostic.
        with patch.object(run.subprocess, "run", return_value=run.subprocess.CompletedProcess(
                ["cjc"], returncode=0, stdout=f"error: {case.expected[0]} in {case.name}.cj")):
            result = case.result()
        self.assertEqual(result["status"], "FAIL")
        self.assertIn("exited 0", result["error"])


if __name__ == "__main__":
    unittest.main()
