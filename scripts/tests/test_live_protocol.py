"""Protocol checks using synthetic events. No network, model, or compiler needed."""
from contextlib import closing
import json
from pathlib import Path
from types import SimpleNamespace
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
with patch.object(sys, "path", [str(ROOT / "e2etests"), *sys.path]), patch.object(sys, "dont_write_bytecode", True):
    import accept_case
    import accept_cli
    import measure
    import protocol
    import compare
    import validate
    import verification


def trial(actions, *, error=False, valid=True):
    events, records = [], []
    for i, tool in enumerate(actions):
        check = tool == "Bash"
        action = dict(type="tool_use", name=tool, id=str(i), input={"command": "python3 check.py"} if check else {})
        events.append(dict(type="assistant", message=dict(model="deepseek-flash", content=[action])))
        if check:
            token = f"{i:024x}"
            records.append(dict(kind="exit" if error else "pass", receipt=token, snapshot=verification.snapshot(ROOT, [])))
            reply = dict(tool_use_id=str(i), is_error=error, content=f"CHECK {token}\n" + ("failed" if error else "PASS 6"))
            events.append(dict(type="user", message=dict(content=[reply])))
    events.append(dict(type="result", subtype="success", usage=dict(input_tokens=3, output_tokens=4), num_turns=2))
    record = {"queries": ["how"], "result_ids": ["example"]} if valid else {"queries": ["bad"], "error": "invalid"}
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "trace.jsonl").write_text(json.dumps(record))
        (Path(tmp) / "checks.jsonl").write_text("\n".join(map(json.dumps, records)))
        row = measure.metrics("\n".join(map(json.dumps, events)), Path(tmp))
    row.update(accepted=True, exit=0, seconds=1.5)
    row["passed"] = protocol.successful(row)
    return row


class LiveProtocolTests(unittest.TestCase):
    def test_verification_requires_clean_evidence_and_preserves_costs(self):
        ok = dict(kind="pass", phase="complete", queue_ms=8, check_ms=120)
        timeout = dict(ok, kind="timeout", phase="cjpm test")
        row = dict(trial(["Edit", "Bash"]), verification=ok, self_checks=[ok], referenced=True)
        for version in (3, 4, 5, 6):
            compare.validate_trial({"protocol": version}, row)
        for record in (dict(ok, check_ms=True), dict(ok, queue_ms=-1), dict(ok, log="private"),
                       dict(ok, phase="/private/path"), dict(ok, kind="warning"), timeout, None):
            with self.subTest(record=record), self.assertRaises(ValueError):
                compare.validate_trial({"protocol": 6}, dict(row, verification=record))
        for checks in ([], [ok, timeout], "missing"):
            with self.subTest(checks=checks), self.assertRaises(ValueError):
                compare.validate_trial({"protocol": 6}, dict(row, self_checks=checks))
        failed = dict(row, self_checks=[timeout], verified_after_edit=False, passed=False, failed_checks=1)
        compare.validate_trial({"protocol": 6}, failed)
        stats = compare.describe([row, failed])
        self.assertEqual(stats["self_timeouts"], 1)
        self.assertEqual(stats["verification_timeouts"], 0)
        self.assertEqual(stats["queue_ms"], 32)
        self.assertEqual(stats["without_cache_read"], 14)
        self.assertIsNone(compare.describe([dict(failed, total=0)])["without_cache_read"])

    def test_compiler_slot_is_exclusive_and_released_on_failure(self):
        try:
            import fcntl
        except ImportError:
            self.skipTest("live compiler slots require POSIX file locks")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "0.lock"
            with self.assertRaisesRegex(ValueError, "missing verification"):
                with verification.slot(folder):
                    self.fail("must fail before entering slot")
            path.touch()
            with path.open("rb") as observer:
                with self.assertRaisesRegex(ValueError, "interrupted"), verification.slot(folder):
                    with self.assertRaises(BlockingIOError):
                        fcntl.flock(observer, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    (Path(folder) / "1.lock").touch()
                    with verification.slot(folder):
                        raise ValueError("interrupted")
                fcntl.flock(observer, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def test_seed_classification_uses_complete_log_not_the_agent_excerpt(self):
        args = SimpleNamespace(skill=None, archive=None)
        command = [sys.executable, "/tmp/accept.py"]
        build = "cjpm build success\n"
        failed = "    [ FAILED ] CASE: check\n"
        end = "ACCEPT ERROR: cjpm test failed with exit code 1\n"
        padding = "prior test passed\n" * 200
        with patch.object(protocol, "prepare"), patch.object(protocol, "check") as check:
            check.side_effect = accept_case.CommandFailure(command, 1, build + padding + failed + padding + end)
            self.assertNotIn(build, str(check.side_effect))
            self.assertIn(failed, str(check.side_effect))
            self.assertEqual(measure.reproduce(args, "auditor_repair"), "种子工程未通过冻结测试")
            compile_error = "error: undeclared identifier\n ==> core/src/policy_test.cj:8:13\n"
            for suffix in (end, end.replace("test failed", "test --no-color failed")):
                check.side_effect = accept_case.CommandFailure(command, 1, build + compile_error + suffix)
                self.assertEqual(measure.reproduce(args, "auditor_incremental"), "种子工程未通过冻结测试")
            for output in (build + "process killed", failed + end, build + "FAILED: 0\n" + end,
                           build + failed + end.replace("test failed", "test --filter foo failed"),
                           build + failed + end + "build aborted",
                           build + failed, build + "error: out of memory\n" + end, "no build output"):
                check.side_effect = accept_case.CommandFailure(command, 1, output)
                with self.assertRaises(accept_case.CommandFailure):
                    measure.reproduce(args, "auditor_repair")
            check.side_effect = accept_case.CommandFailure(["cjpm", "test"], 1, failed + padding + "warning: w\n" + padding)
            self.assertEqual(measure.reproduce(args, "bench_render"), "cjpm test 产生警告")

    def test_verification_preserves_first_failure_and_discards_paths(self):
        command = [sys.executable, "/private/path/accept.py"]
        for exc, kind, phase in (
                (subprocess.TimeoutExpired(command, 120), "timeout", "accept.py"),
                (accept_case.CommandFailure(command, 0, "secret"), "warning", "accept.py"),
                (accept_case.CommandFailure(["cjpm", "test"], 1, "secret"), "exit", "cjpm test"),
                (ValueError("check demo output differs: secret"), "validation", "check demo output"),
                (FileNotFoundError("/private/path"), "os", "environment")):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as folder:
                (Path(folder) / "0.lock").touch()
                with patch.object(protocol, "check", side_effect=exc) as run:
                    result = verification.check(folder, None, None, None, None)
                    run.assert_called_once()
                self.assertEqual((result["kind"], result["phase"]), (kind, phase))
                self.assertNotRegex(json.dumps(result), "secret|private")

    @unittest.skipUnless(hasattr(accept_case.os, "killpg"), "POSIX process groups")
    def test_timeout_and_cancellation_stop_compiler_tree_and_reap_child(self):
        for exc in (subprocess.TimeoutExpired(["cjpm", "test"], 120), SystemExit(143)):
            with (self.subTest(reason=type(exc)), patch.object(subprocess, "Popen") as popen,
                  patch.object(accept_case.os, "killpg") as kill):
                process = popen.return_value.__enter__.return_value
                process.communicate.side_effect = exc
                with patch.dict(accept_case.os.environ, {"DEEPSEEK_API_KEY": "private"}):
                    with self.assertRaises(type(exc)) as caught:
                        accept_case.run(ROOT, "cjpm", "test")
                self.assertIs(caught.exception, exc)
                kill.assert_called_once_with(process.pid, accept_case.signal.SIGKILL)
                process.wait.assert_called_once()
                self.assertTrue(popen.call_args.kwargs["start_new_session"])
                self.assertNotIn("DEEPSEEK_API_KEY", popen.call_args.kwargs["env"])

    @unittest.skipUnless(hasattr(accept_case.os, "killpg"), "Linux verification pool")
    def test_waiter_reserves_admission_but_releases_it_before_running(self):
        import fcntl

        with tempfile.TemporaryDirectory() as folder:
            lock = Path(folder) / "0.lock"
            lock.touch()
            with lock.open("rb") as busy, (Path(folder) / "queue").open("a") as observer:
                fcntl.flock(busy, fcntl.LOCK_EX)

                def release(_):
                    with self.assertRaises(BlockingIOError):
                        fcntl.flock(observer, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    fcntl.flock(busy, fcntl.LOCK_UN)

                with patch.object(verification.time, "sleep", side_effect=release) as wait:
                    with verification.slot(folder):
                        wait.assert_called_once()
                        fcntl.flock(observer, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def test_requires_valid_search_and_success_after_last_edit(self):
        self.assertTrue(trial(["Edit", "Bash"])["passed"])
        for actions in (["Bash"], ["Edit"], ["Bash", "Edit"], ["Edit", "Bash", "Edit"]):
            self.assertFalse(trial(actions)["passed"])
        self.assertFalse(trial(["Edit", "Bash"], error=True)["passed"])
        self.assertFalse(trial(["Edit", "Bash"], valid=False)["passed"])

    def test_cannot_claim_pass_when_verification_is_missing(self):
        row = trial(["Edit", "Bash"])
        compare.validate_trial({"protocol": 3}, row)
        for change in ({"verified_after_edit": False}, {"accepted": False}, {"queries": 0}, {"total": 1000},
                       {"checks": -1}, {"seconds": float("nan")}, {"models": ["wrong"]}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                compare.validate_trial({"protocol": 3}, {**row, **change})

    def test_node_only_expansions_do_not_hide_cost_or_replace_a_search(self):
        nodes = {"mode": "leaves", "queries": [], "result_ids": ["leaf"], "response_characters": 300}
        mixed = {"mode": "indexes", "queries": ["query"], "result_ids": ["index"], "response_characters": 120}
        with tempfile.TemporaryDirectory() as tmp:
            trace = Path(tmp) / "trace.jsonl"
            trace.write_text(json.dumps(nodes))
            self.assertEqual(measure.metrics("", Path(tmp))["searches"], 0)
            trace.write_text("\n".join(map(json.dumps, [nodes, mixed, dict(nodes, error="failed")])))
            stats = measure.metrics("", Path(tmp))
        self.assertEqual((stats["searches"], stats["queries"], stats["characters"]), (1, 1, 120))
        self.assertEqual((stats["node_calls"], stats["node_characters"]), (1, 300))
        row = dict(trial(["Edit", "Bash"]), node_calls=1, node_characters=300, characters=120, referenced=True)
        compare.validate_trial({"protocol": 4}, row)
        self.assertEqual(compare.describe([row])["lookup_characters"], 420)
        for bad in (dict(node_calls=-1), dict(node_characters=0), dict(node_calls=0)):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                compare.validate_trial({"protocol": 4}, {**row, **bad})
        del row["node_characters"]
        with self.assertRaisesRegex(ValueError, "missing node"):
            compare.validate_trial({"protocol": 4}, row)

    def test_timeout_is_a_failure_with_unknown_cost(self):
        row = dict(trial(["Edit", "Bash"]), referenced=True)
        missing = dict(row, exit="timeout", passed=False, total=0, tokens=dict.fromkeys(row["tokens"], 0))
        stats = compare.describe([row, missing])
        self.assertEqual((stats["passed"], stats["trials"], stats["unreported"]), (1, 2, 1))
        for name in ("total", "token_median", "token_p90", "token_sd"):
            self.assertIsNone(stats[name])

    def test_independent_pass_without_edit_is_kept_as_protocol_failure(self):
        row = trial(["Bash"])
        self.assertTrue(row["accepted"])
        self.assertFalse(row["passed"])
        compare.validate_trial({"protocol": 3}, row)
        for change in (dict(verified_after_edit=True, passed=True), dict(checks=2),
                       dict(edits_after_check=1), dict(searches=2)):
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, "tool counts"):
                compare.validate_trial({"protocol": 3}, {**row, **change})

    def test_assertion_guards_ignore_comments_and_strings(self):
        code = accept_case.source_code('/* func fail() {} */ let message = "func assertEqual()"')
        self.assertNotIn("assertEqual", code)
        for bad in ("func /*x*/ assertEqual() {}", "func fail() {}", "func expectNotEqual() {}"):
            with self.assertRaisesRegex(ValueError, "replace assertion"):
                accept_case.source_code(bad)

    def test_malformed_profile_fails_before_running_a_build(self):
        task = accept_case.ROOT / "cjpm_profile_fix"
        data = accept_case.manifest(task / "seed")
        for bad in ([], 42, {"test": {"env": []}}):
            with patch.object(accept_case, "manifest", return_value={**data, "profile": bad}):
                with self.assertRaisesRegex(ValueError, "TOML table"):
                    accept_case.allowed_config(task, task)

    def test_frozen_syntax_rejects_diagnostics_even_with_output_and_exit_zero(self):
        def fake_format(argv, *, cwd, **kwargs):
            (Path(cwd) / "formatted.cj").write_text("unchanged")
            return subprocess.CompletedProcess(argv, 0, "\x1b[31merror\x1b[0m: expected expression")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            test = root / "example_test.cj"
            test.write_text("func broken() { !@ }")
            errors = []
            with patch.object(subprocess, "check_output", return_value="cjfmt Version: 1.0.6"), \
                    patch.object(subprocess, "run", side_effect=fake_format):
                validate.check_frozen_tests([root], errors, True)
            self.assertTrue(errors and "expected expression" in errors[0])
            self.assertEqual(test.read_text(), "func broken() { !@ }")
            self.assertFalse((root / "formatted.cj").exists())

    def test_cli_counts_follow_both_top_level_and_suite_methods(self):
        with tempfile.TemporaryDirectory() as tmp:
            task = Path(tmp) / "json_config"
            task.mkdir()
            (task / "json_config_test.cj").write_text("@Test\nfunc first() {}\n@TestCase\nfunc second() {}")
            errors = []
            validate.check_frozen_tests([task], errors, False)
            self.assertEqual(errors, ["CLI test count differs: json_config (2)"])

    def test_seed_sources_and_actual_test_name_are_preserved(self):
        for name, test in (("bounded_mailbox_fix", "bounded_mailbox_test.cj"),
                           ("source_catalog_increment", "source_catalog_test.cj")):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as tmp:
                task = accept_case.ROOT / name
                project = Path(tmp) / "project"
                protocol.prepare(task, project, accept_case.DEFAULT_SKILL, None)
                self.assertEqual((task / test).read_bytes(), (project / "src" / test).read_bytes())
                editable = protocol.specification(task)["editable"]
                self.assertGreater(len(editable), 1)
                for p in editable:
                    self.assertEqual((project / p).read_bytes(), (task / "seed" / p).read_bytes())
                (project / "src/extra.cj").touch()
                with self.assertRaisesRegex(ValueError, "unexpected or missing"):
                    protocol.check(task, project, accept_case.DEFAULT_SKILL, None)

    def test_mechanism_in_a_comment_does_not_satisfy_the_task(self):
        task = accept_case.ROOT / "decimal_invoice"
        with tempfile.TemporaryDirectory() as tmp:
            project, dest = Path(tmp) / "project", Path(tmp) / "fresh"
            for folder in (project, dest):
                (folder / "src").mkdir(parents=True)
                (folder / "src/main.cj").write_text("package decimal_invoice\n// Decimal HalfUp\n")
            test = accept_cli.frozen_test(task)
            (project / "src" / test.name).write_bytes(test.read_bytes())
            with self.assertRaisesRegex(ValueError, "missing required mechanism"):
                accept_cli.sources(task, project, dest)

    def test_cli_knowledge_and_editable_files(self):
        self.assertEqual(protocol.TARGETS.keys(), accept_cli.TESTS.keys())
        db = accept_case.DEFAULT_SKILL / "references/knowledge.sqlite3"
        with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as conn:
            for name, docs in protocol.TARGETS.items():
                spec = protocol.specification(accept_case.ROOT / name)
                self.assertTrue(docs)
                self.assertEqual(accept_cli.TESTS[name], spec["tests"])
                self.assertTrue(all(p.startswith("src/") and not p.endswith("_test.cj") for p in spec["editable"]))
                for doc in docs:
                    self.assertIsNotNone(conn.execute(
                        "SELECT id FROM documents WHERE id=? AND availability='documented'", (doc,)).fetchone(), doc)
