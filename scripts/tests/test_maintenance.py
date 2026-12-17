"""Exercise failure paths, version drift and the link from knowledge to regression cases."""

import subprocess
import sys
import tempfile
import unittest
import zipfile
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import edition
import knowledge
from maintenance import gates, upgrade


class MaintenanceTests(unittest.TestCase):
    def test_sdk_identity(self):
        self.assertTrue(edition.matches_toolchain(f"Cangjie Compiler: {edition.CANGJIE} (cjnative)"))
        for suffix in (".1", "-beta.2", "0", "+daily", "rc2"):
            self.assertFalse(edition.matches_toolchain(edition.CANGJIE + suffix))

    def test_target_cannot_be_a_path_or_the_current_version(self):
        for target in (edition.CANGJIE, "--help", "1.2.3/a", "1.3", "1.0.6..", "1.02.3"):
            with self.assertRaises(ValueError):
                upgrade.plan(target)
        with self.assertRaises(ValueError):
            upgrade.plan("2.0.0", ROOT, None)

    def test_unknown_target_is_not_inferred_from_an_old_release(self):
        with (
            patch.object(upgrade, "git", return_value="fake"),
            patch.object(upgrade, "version_pins", return_value=[]),
        ):
            result = upgrade.plan("9.1.0-beta.1")
        self.assertIsNone(result["unverified_stdx_hint"])
        self.assertIsNone(result["comparison"])

    def test_no_worktree_on_existing_branch_or_dirty_base(self):
        plan = {"base_commit": "1234", "branch": "cangjie-2.0.0"}
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "next"
            for answers in (["M file"], ["", "wrong"], ["", "1234", "origin/cangjie-2.0.0"]):
                with patch.object(upgrade, "git", side_effect=answers), self.assertRaises(ValueError):
                    upgrade.create_worktree(plan, dest)
            self.assertFalse(dest.exists())

    def test_impact_joins_examples_probes_queries_and_corrections(self):
        with closing(knowledge.connect()) as db:
            entry = "examples.collections.hashmap-counting"
            api = upgrade.read(ROOT / "tests/api_calls/corrections.json")[0]["doc_id"]
            lang = next(iter(upgrade.read(ROOT / "tests/language/lock.json")))
            ids = [entry, api, lang, "std.core.struct.array.slice"]
            result = {d["id"]: d for d in upgrade.impact(db, ids)}
            self.assertTrue(result[entry]["queries"])
            self.assertTrue(result[entry]["examples"])
            self.assertTrue(result[api]["corrected_overloads_zero_based"])
            self.assertTrue(result[lang]["language_probe"])
            self.assertTrue(result["std.core.struct.array.slice"]["contracts"])
            with self.assertRaises(ValueError):
                upgrade.impact(db, ["id.not.present"])

    def test_reuse_requires_identical_inputs_and_intact_outputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "log"
            gates.write(output, {"verified": True})
            inputs = {"tree": "a"}
            previous = {
                "inputs": inputs,
                "passed": {"sdk": {"files": {str(output): gates.digest(output)}}},
            }
            self.assertTrue(gates.reusable(previous, inputs, "sdk"))
            self.assertFalse(gates.reusable(previous, {"tree": "b"}, "sdk"))
            self.assertFalse(gates.reusable(previous, inputs, "browser"))
            gates.write(output, {"verified": False})
            self.assertFalse(gates.reusable(previous, inputs, "sdk"))
            output.unlink()
            self.assertFalse(gates.reusable(previous, inputs, "sdk"))

    def test_coverage_drop_cannot_hide_behind_the_same_count(self):
        old = upgrade.read(gates.SDK_REFERENCE)
        new = dict(old, database_sha256=gates.digest(knowledge.DEFAULT_DB))
        gates.compare_coverage(new, old)
        changed = new["leaves_without_sdk_probe"][:-1] + ["new.gap"]
        with self.assertRaisesRegex(ValueError, "new.gap"):
            gates.compare_coverage(dict(new, leaves_without_sdk_probe=changed), old)

    def test_triage_preserves_cause_and_row(self):
        labels = [{"query": "q", "relevant": wanted} for wanted in ([], ["x"], ["y"], ["z"])]
        details = [
            dict(negative=not label["relevant"], rank=rank, row=i, paths=["z"])
            for i, (rank, label) in enumerate(zip((None, None, 2, 1), labels), 1)
        ]
        result = list(gates.failures(labels, {"details": details}, "fixture"))
        self.assertEqual(
            [(r["row"], r["issue"]) for r in result],
            [(1, "false_positive"), (2, "miss"), (3, "ranking")],
        )

    def test_current_triage_requires_each_independent_report(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(gates, "CORPORA", ()):
            folder = Path(tmp)
            self.assertEqual(gates.triage(gates.REFERENCES)["queries"], [])
            misses = 0
            for name in gates.EXTRAS:
                with self.assertRaises(FileNotFoundError):
                    gates.triage(folder, "-check")
                labels = gates.LABELS / f"{name}.json"
                rows = [
                    dict(row=i, negative=not q["relevant"], rank=None, paths=[])
                    for i, q in enumerate(upgrade.read(labels), 1)
                ]
                misses += sum(not r["negative"] for r in rows)
                gates.write(folder / f"{name}-check.json", {
                    "sha256": {labels.relative_to(ROOT).as_posix(): gates.digest(labels)},
                    "variants": {"python_hybrid": {"details": rows}},
                })
            issues = gates.triage(folder, "-check")
            self.assertEqual(issues["counts"], {"miss": misses})
            self.assertEqual({q["corpus"] for q in issues["queries"]}, set(gates.EXTRAS))

    def test_failed_gate_never_packages_or_records_success(self):
        import argparse

        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(gates, "REPORTS", Path(tmp)),
            patch.object(gates, "snapshot", return_value={"tree": "stable"}),
            patch.object(gates, "run_step", side_effect=ValueError("expected failure")),
            patch.object(gates, "package") as package,
        ):
            with self.assertRaisesRegex(ValueError, "expected failure"):
                gates.run(argparse.Namespace(command="release", resume=False))
            package.assert_not_called()
            result = upgrade.read(Path(tmp) / "harness/release.json")
            self.assertEqual(result["stage"], "regression")
            self.assertEqual(result["state"], "failed")

    def test_archive_and_import_directory_must_match(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            module = folder / "stdx.encoding.json.cjo"
            module.write_bytes(b"version a")
            archive = folder / "stdx.zip"
            with zipfile.ZipFile(archive, "w") as z:
                z.writestr("dynamic/stdx/" + module.name, module.read_bytes())
            gates.compare_stdx(folder, archive)
            module.write_bytes(b"version b")
            with self.assertRaisesRegex(ValueError, "mismatched"):
                gates.compare_stdx(folder, archive)

    def test_candidate_lock_maps_only_known_layouts(self):
        files = {"docs/a.html": "1", "extension/docs/b.md": "2", "process.cj": "3"}
        result = upgrade.draft_sources(files, "1.4.0", "1.4.0.1")
        self.assertEqual(len(result), 3)
        self.assertEqual(result["https://cj-docs.gitcode.com/zh/1.4.0/a.html"], "1")
        self.assertTrue(any("/v1.4.0.1/" in url for url in result))
        with self.assertRaises(ValueError):
            upgrade.draft_sources({"unrelated.txt": "?"}, "1.4.0", "1.4.0.1")
        with self.assertRaises(ValueError):
            upgrade.draft_sources(files, "1.4.0", "bad/version")

    def test_a_better_average_does_not_hide_lost_queries(self):
        from maintenance.benchmark import changes

        def sample(ranks, sha="a"):
            entries = [{"row": i, "negative": False, "rank": n} for i, n in enumerate(ranks, 1)]
            return {
                "sha256": {"scripts/tests/data/q.json": sha},
                "dataset": "q.json",
                "variants": {"python_hybrid": {"details": entries}},
            }

        old = sample([1, None, None, 4])
        self.assertEqual(changes(old, sample([3, 1, 1, 5])), {"lost": [1], "gained": [2, 3]})
        with self.assertRaises(ValueError):
            changes(old, sample([1, 1, 1, 1], "b"))

    def test_no_implicit_execution(self):
        result = subprocess.run(
            [sys.executable, str(ROOT / "maintain.py"), "release"], capture_output=True
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b"--execute", result.stderr)


if __name__ == "__main__":
    unittest.main()
