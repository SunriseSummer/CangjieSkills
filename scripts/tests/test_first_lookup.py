"""Exercise live-measurement boundaries without credentials or an installed SDK."""

import contextlib
import csv
import io
import json
from pathlib import Path
import runpy
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2] / "e2etests"
with patch.object(sys, "path", [str(ROOT), *sys.path]):
    import accept_case
    import accept_cli
    import compare
    import diagnostics
    import measure
    import verification


class FirstLookupTests(unittest.TestCase):
    def metrics(self, *events):
        with tempfile.TemporaryDirectory() as folder:
            trace = Path(folder) / "trace.jsonl"
            trace.write_text("\n".join(json.dumps(e) for e in events), encoding="utf-8")
            return measure.metrics("", trace.parent)

    def test_rewrites_and_expansion_cannot_retroactively_rescue_first_query(self):
        node = dict(mode="leaves", result_ids=["target"], response_characters=20)
        later = dict(queries=["rewrite"], result_ids=["target"], response_characters=10)
        for first in (dict(queries=["bad"], error="invalid"), dict(queries=["empty"], result_ids=[])):
            row = self.metrics(node, first, later)
            self.assertEqual(row["first_hits"], [])
            self.assertEqual(row["hits"], ["target"])
            self.assertEqual(row["node_calls"], 1)
        self.assertEqual(self.metrics(node, later)["first_hits"], ["target"])
        self.assertEqual(self.metrics(node)["hits"], [])

    def test_mixed_batch_counts_once_and_exports_only_counts(self):
        row = self.metrics(dict(mode="leaves", queries=["a", "b"], result_ids=["i", "j"], response_characters=12))
        self.assertEqual((row["searches"], row["queries"], row["characters"], row["node_calls"]), (1, 2, 12, 0))
        self.assertEqual(row["first_hits"], ["i", "j"])
        ok = dict(kind="pass", phase="complete", queue_ms=0, check_ms=2)
        row.update(verification=ok, self_checks=[ok], checks=1, tools={"Edit": 1, "Bash": 2},
                   verified_after_edit=True, passed=True, accepted=True, models=["deepseek-flash"],
                   status="success", exit=0, seconds=1, turns=4, target_count=2,
                   first_referenced=["i"], referenced=["i", "j"])
        meta = dict(protocol=7)
        compare.validate_trial(meta, row)
        for invalid in (dict(first_referenced=["k"]), dict(target_count=True), dict(target_count=1),
                        dict(referenced=["i", "i"]), dict(first_referenced="i"), dict(hits=["j"]), dict(searches=0)):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                compare.validate_trial(meta, dict(row, **invalid))
        clean = dict(row, referenced=True, first_referenced=True, first_reference_count=1, reference_count=2)
        other = dict(clean, target_count=0, reference_count=0, first_reference_count=0, referenced=False, first_referenced=False,
                     checks=2, failed_checks=1, self_checks=[ok, ok])
        totals = compare.describe([clean, other])
        self.assertEqual([totals[k] for k in ("trials", "labeled_trials", "first_referenced", "first_clean")],
                         [2, 1, 1, 1])
        self.assertIsNone(totals["token_p90"])

    def test_verifier_counts_cannot_establish_the_order_of_edits(self):
        ok = dict(kind="pass", phase="complete", queue_ms=0, check_ms=25)
        fail = dict(ok, kind="exit", phase="cjpm build")
        row = self.metrics()
        row.update(verification=ok, self_checks=[fail, fail, fail, ok], seconds=1, turns=12,
                   tools={"Bash": 4, "Edit": 2}, accepted=True, passed=False, verified_after_edit=False,
                   referenced=False, first_referenced=False, target_count=0, first_reference_count=0,
                   reference_count=0)
        stats = compare.describe([row])
        self.assertEqual((stats["checks"], stats["failed_checks"]), (0, 0))
        self.assertEqual((stats["recorded_checks"], stats["recorded_failures"]), (4, 3))
        self.assertEqual((stats["check_disagreements"], stats["first_clean"]), (1, 0))
        self.assertEqual((stats["accepted"], stats["passed"]), (1, 0))
        # Opposite discrepancies in two trials must not cancel out.
        other = dict(row, self_checks=[], checks=4, failed_checks=3)
        self.assertEqual(compare.describe([row, other])["check_disagreements"], 2)

    def test_receipt_links_noncanonical_commands_to_final_files_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            project = root / "project"
            project.mkdir()
            source = project / "main.cj"
            source.write_text("main() {}")
            mark = "a" * 24
            record = dict(kind="pass", receipt=mark, snapshot=verification.snapshot(project, [source.name]))
            log = root / "checks.jsonl"
            log.write_text(json.dumps(record))
            bash = dict(name="Bash", id="1", input={"command": "python3  ./check.py"})
            calls = [dict(name="Edit"), bash]
            receipt = f"CHECK {mark}\nPASS 3"

            def verify(content):
                reply = dict(tool_use_id="1", content=content)
                result = verification.reconcile(root, [source.name], calls, [dict(type="user", message=dict(content=[reply]))])
                self.assertEqual(result["self_checks"], [{"kind": "pass"}])
                return result["verified_after_edit"]

            self.assertTrue(verify(receipt))
            for bad in ("PASS 3", receipt.replace("a", "b"), receipt + "\n" + receipt, "CHECK " + mark):
                self.assertFalse(verify(bad))
            source.write_text("main() { 0 }")
            self.assertFalse(verify(receipt))
            source.unlink()
            self.assertFalse(verify(receipt))

    def test_package_assertion_guard_ignores_class_methods_strings_and_nested_comments(self):
        source = '''
            /* { /* inner */ func fail() */
            class Handle {
                let mark = #"} func fail()"#
                public func fail() { println("}") }
            }
            // func assertEqual()
            func failureCount(): Int64 { 0 }
        '''
        cleaned = diagnostics.source_code(source)
        self.assertIn("func fail()", cleaned)
        self.assertNotIn("assertEqual", cleaned)
        for name in ("fail", "\x60assertEqual\x60", "expectEqual", "assertNotEqual", "expectNotEqual"):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "package scope"):
                diagnostics.source_code(source + f"func /* {{ */ {name}() {{}}")

    def test_redaction_cannot_read_the_parameter_even_to_suppress_a_warning(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "src").mkdir()
            file = root / "src/solution.cj"
            decl = "public func auditLine(raw: ?String, /*unused*/ _ : String): String"
            good = decl + ' { let _ = UInt16.tryParse("1"); "secret=[redacted]" }'
            file.write_text(good, encoding="utf-8")
            accept_case.review("safe_fields", root)
            for replacement in ("secret", "otherName"):
                bad = good.replace("_ : String", replacement + ": String").replace(
                    "let _ = UInt16", "let _ = " + replacement + "; let _ = UInt16")
                for prefix in ("// " + decl, 'let hint = "' + decl + '"', good):
                    file.write_text(prefix + "\n" + bad, encoding="utf-8")
                    with self.assertRaisesRegex(ValueError, "unbound"):
                        accept_case.review("safe_fields", root)

    def test_both_cli_paths_verify_final_newlines_and_reject_extra_output(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "task.md").write_text("\x60\x60\x60text\nabc\n\x60\x60\x60\n", encoding="utf-8")
            suffix = "\ncjpm run finished\n"
            with patch.object(accept_cli, "execute", return_value="abc\n") as run, \
                    patch.object(accept_cli, "run", return_value="abc\n" + suffix) as cjpm:
                accept_cli.cli(root, root, {})
                for actual, expected in (("abc", "line 1, column 4"), ("abc\n\n", "line 2, column 1"),
                                         ("abc\nlog", "line 2, column 1")):
                    for target, end in ((run, ""), (cjpm, suffix)):
                        with self.subTest(actual=actual), self.assertRaisesRegex(ValueError, expected):
                            target.return_value = actual + end
                            accept_cli.cli(root, root, {})
                        target.return_value = "abc\n" + end

    def test_only_the_final_complete_summary_counts(self):
        tasks = ("auditor_repair", "auditor_incremental", "macro_native_source_auditor",
                 "event_ledger_archive", "secure_local_sync")
        validators = [accept_case.require_passed]
        validators.extend(runpy.run_path(str(ROOT / name / "accept.py"))["require_passed"] for name in tasks)
        clean = "Summary: TOTAL: 3\n    PASSED: 3, SKIPPED: 0, ERROR: 0\n    FAILED: 0\n"
        for validate in validators:
            validate(clean.replace("3", "1") + clean + "cjpm test success\n", 3)
            for tail in (clean.replace("SKIPPED: 0", "SKIPPED: 1"), clean.replace("PASSED: 3", "PASSED: 2"),
                         clean.replace("FAILED: 0", "FAILED: 1"), clean.replace("ERROR: 0", "ERROR: 1"),
                         clean.replace("TOTAL: 3", "TOTAL: 33"), "Summary: TOTAL: 3\n    FAILED: 0\n"):
                with self.subTest(script=validate.__module__, tail=tail), self.assertRaises(ValueError):
                    validate(clean + tail, 3)
            with self.assertRaises(ValueError):
                validate("FAILED: 0\n", 3)

    def test_auditor_xml_must_cover_each_frozen_case_once(self):
        module = runpy.run_path(str(ROOT / "macro_native_source_auditor/quality.py"))
        suite = '<testsuite tests="2" errors="0" failures="0" skipped="0">'
        content = suite + '<testcase name="a"/><testcase name="b"/></testsuite>'
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
            path = Path(tmp) / "report.xml"

            def errors(text):
                path.write_text(text, encoding="utf-8")
                gate = module["Gate"]()
                module["check_reports"]([path], ["a", "b"], gate)
                return gate.failures

            self.assertFalse(errors(content))
            for bad in ("", "<reports/>", content.replace('name="a"', 'name="b"'),
                        content.replace('name="b"', 'name="c"'), content.replace('tests="2"', 'tests="1"'),
                        content.replace('skipped="0"', 'skipped="1"'), content.replace(' errors="0"', ''),
                        *(content.replace('name="b"/>', f'name="b"><{kind}/></testcase>')
                          for kind in ("skipped", "error", "failure"))):
                with self.subTest(xml=bad):
                    self.assertTrue(errors(bad))

    def test_lint_csv_keeps_locations_and_limits_output(self):
        programs = [ROOT / task / "quality.py" for task in
                    ("auditor_repair", "auditor_incremental", "macro_native_source_auditor")]
        self.assertEqual(len({p.read_bytes() for p in programs}), 1)
        module = runpy.run_path(str(programs[0]))
        lint = module["lint_sources"]
        allow = sorted(module["SUGGESTION_ALLOWLIST"])[0]
        header = ["SourceFile", "Line", "Column", "Description", "DefectType", "DefectLevel"]

        def simulate(command, project):
            with (project / command[-1]).open("w", encoding="utf-8", newline="") as f:
                writer = csv.writer(f)
                writer.writerow(header)
                writer.writerow(["core/src/a.cj", 2, 4, "accepted", allow, "SUGGESTIONS"])
                writer.writerow(["core/src/a.cj", 4, 1, 5, 2, "short, message", allow + "_extra", "SUGGESTIONS"])
                writer.writerow(["/sdk/lib.cj", 8, 9, "unrelated", "X", "MANDATORY"])
                writer.writerow(["bad row"])
                for i in range(5):
                    writer.writerow([project / "core/src/b.cj", 6, i, "fix", "R", "MANDATORY"])
            return 0, ""

        with tempfile.TemporaryDirectory() as folder, patch.dict(lint.__globals__, MEMBERS=("core",), run=simulate):
            root = Path(folder)
            (root / "reports/lint").mkdir(parents=True)
            gate = module["Gate"]()
            with contextlib.redirect_stdout(io.StringIO()):
                _, local, external = lint(root, root / "reports", gate)
            self.assertEqual((local, external), (7, 1))
            details = "\n".join(gate.failures)
            self.assertIn("malformed cjlint", details)
            self.assertIn("core/src/a.cj:4:1 " + allow + "_extra short, message", details)
            self.assertIn("core/src/b.cj:6:0 R fix", details)
            self.assertIn("(+2 more)", details)
            self.assertNotIn("accepted", details)
            self.assertNotIn(str(root), details)
            text = diagnostics.diagnostic("test ok\n" * 600 + "\nQUALITY FAIL - " + details + "\n" * 1500)
            self.assertLessEqual(len(text), 2500)
            self.assertIn("core/src/b.cj:6:0 R fix", text)


if __name__ == "__main__":
    unittest.main()
