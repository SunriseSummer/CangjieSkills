"""SQLite example extraction, review-lock and safe execution boundaries."""
from __future__ import annotations

from pathlib import Path, PurePosixPath
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "validation"))
import check_fragments
import test_examples as runner
import validate_structure


def row(content, path="logical/leaf.md"):
    return dict(id="leaf", title="Array", summary="Slice", path=path, body=content)


class StorageTests(unittest.TestCase):
    def test_nested_delimiters_and_signature(self):
        rows = [row("~~~cj role=signature\nfunc a()\n~~~\n"
                    "  ````cangjie cjtest=syntax id=string form=expr\n"
                    '  "```"\n  ````\n')]
        blocks, errors = runner.extract(rows)
        self.assertEqual(errors, [])
        self.assertEqual([b.content for b in blocks], ['"```"\n'])
        self.assertEqual(blocks[0].line, 4)

    def test_unknown_unclosed_and_unclassified(self):
        for bad in ("```cj\nmain() {}\n```",
                    "~~~cangjie cjtest=syntax id=bad\nmain() {}\n```",
                    "```cangjie cjtest=syntax id=a id=b\n```",
                    "> ```cj cjtest=run id=nested\n> ```",
                    "```cangjie cjtest=typo id=x\n```"):
            with self.subTest(bad=bad):
                blocks, issues = runner.extract([row(bad)])
                self.assertTrue(issues + runner.validate(blocks))

    def test_negative_must_check_diagnostic(self):
        blocks, _ = runner.extract([row("```cj cjtest=compile id=bad exit=1\nmain() {}\n```")])
        self.assertIn("stderr", runner.validate(blocks)[0].reason)

    def test_cross_document_attachments_and_duplicates(self):
        code = "```cj cjtest=run id=one\nmain() {}\n```\n"
        expected = "```text cjtest=expect for=one\nok\n```\n"
        for rows in ([row(code), row(expected, "other.md")], [row(code + expected * 2)]):
            blocks, issues = runner.extract(rows)
            self.assertEqual(issues, [])
            self.assertTrue(runner.validate(blocks))

    def test_project_file_must_be_safe_and_unique(self):
        project = "```toml cjtest=project file=cjpm.toml id=p\n```\n"
        for attr in ("file=../outside", "file=C:/absolute", "file=cjpm.toml", ""):
            blocks, issues = runner.extract([row(project + f"```cj cjtest=file project=p {attr}\n```")])
            self.assertEqual(issues, [])
            self.assertTrue(runner.validate(blocks), attr)

    def test_lock_binds_doc_body_summary_code_and_expected_output(self):
        docs = {"leaf": row("```cj cjtest=run id=one\nmain() {}\n```\n"
                            "```text cjtest=expect for=one\nok\n```")}
        blocks, _ = runner.extract(docs.values())
        links = {}
        first = runner.catalog(blocks, docs, links)
        self.assertEqual(links, {"one": ("leaf",)})
        for key in ("summary", "body"):
            old = docs["leaf"][key]
            docs["leaf"][key] += "!"
            self.assertEqual(runner.changed_tests(runner.catalog(blocks, docs, {}), first), ["one"])
            docs["leaf"][key] = old
        for block in blocks:
            old = block.content
            block.content += "!"
            self.assertNotEqual(first, runner.catalog(blocks, docs, {}))
            block.content = old
        self.assertEqual(runner.changed_tests({}, first), ["one"])

    def test_invalid_probe_links(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "unknown.cj").write_text("// doc: missing\n// stdout: ok\nmain() {}\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "unknown doc ID"):
                runner.probes(Path(tmp), {})

    def test_network_example_gated_and_sdk_version_explicit(self):
        block = runner.Block(Path("doc"), 1, "cangjie", "let s = ServerBuilder()", {})
        self.assertIn("network", runner.environment_skip(block, set()))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            runner.create_single_project(root, "main() {}", "example")
            self.assertIn('cjc-version = "1.0.6"', (root / "cjpm.toml").read_text())
            self.assertTrue((root / "src/main.cj").read_text().startswith("package cjdoc_example\n"))

    def test_fragment_fixtures_preserve_source(self):
        block = runner.Block(Path("doc"), 1, "cangjie", "list.clear()\n",
                             {"id": "test", "cjtest": "syntax", "form": "stmt"})
        source = check_fragments.source_for(block, {"import": "collection", "context": "arraylist"})
        self.assertIn("import std.collection.*", source)
        self.assertIn(block.content, source)
        with self.assertRaises(ValueError):
            check_fragments.source_for(block, {"command": "other"})

    def test_links_resolve_as_logical_paths(self):
        got = validate_structure.local_targets(PurePosixPath("a/b/c.md"),
              "[目录](../%E7%9B%AE%E5%BD%95.md#h)\n[外链](https://example.com)\n```txt\n[x](bad.md)\n```")
        self.assertEqual(got, [PurePosixPath("a/目录.md")])

    def test_build_hook_requires_both_stages_in_order(self):
        block = runner.Block(Path("doc"), 1, "cangjie", "main(): Int64 { 0 }",
                             {"id": runner.BUILD_SCRIPT_ID, "cjtest": "skip"})

        def build(command, temp, timeout):
            log = temp / "build-script-cache/release/hookprobe/bin/script-log"
            log.parent.mkdir(parents=True)
            log.write_text(events, encoding="utf-8")
            return runner.CommandResult(command, 0, "", "", False, 1)

        with patch.object(runner, "run_command", side_effect=build):
            events = "POST-BUILD\nPRE-BUILD"
            self.assertEqual(runner.run_build_script(block, False).status, "FAIL")
            events = "PRE-BUILD\nPOST-BUILD"
            self.assertEqual(runner.run_build_script(block, False).status, "PASS")

    def test_default_invocation_never_launches_tools(self):
        with patch.object(sys, "argv", ["test_examples.py", "--list", "--strict"]), \
             patch.object(runner, "run_command", side_effect=AssertionError("unexpected run")), \
             patch.object(runner, "tool_version", side_effect=AssertionError("unexpected subprocess")):
            self.assertEqual(runner.main(), 0)

    def test_fragments_are_present_and_known(self):
        cases = list(check_fragments.inventory(runner.knowledge.DEFAULT_DB))
        self.assertGreaterEqual(len(cases), 300)
        self.assertGreaterEqual(sum(bool(c[3]) for c in cases), 8)


if __name__ == "__main__":
    unittest.main()
