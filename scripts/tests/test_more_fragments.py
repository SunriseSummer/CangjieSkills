"""Review barriers and compiler behavior for declaration, package and value fixtures."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "validation"))
import check_fragments as fragments
import test_examples as examples


def snippet(text, language="cangjie", doc="guide", key="example"):
    return examples.Block(Path(doc), 1, language, text, {"id": key, "cjtest": "syntax", "form": "stmt"})


def result(code=0, stderr="", timeout=False):
    return examples.CommandResult([], code, "", stderr, timeout, 1)


class FixtureTests(unittest.TestCase):
    def test_every_syntax_id_has_a_reviewed_fixture(self):
        cases = list(fragments.inventory(examples.knowledge.DEFAULT_DB))
        self.assertGreaterEqual(len(cases), 415)
        self.assertGreaterEqual(sum(c.assertions for c in cases), 153)
        self.assertGreaterEqual(sum(c.strategy == "declarations" for c in cases), 98)
        self.assertTrue(any(c.strategy == "packages" and c.error for c in cases))

    def test_exact_cli_arguments_only(self):
        text = " ".join(fragments.CJPM_INIT)
        config = {"cjpm_init": True}
        self.assertEqual(fragments.source_for(snippet(text, "shell"), config), text)
        for extra in ("\ncjpm run", " --workspace", " && exit 0"):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                fragments.source_for(snippet(text + extra, "shell"), config)

    def test_each_signature_generates_its_own_call(self):
        lines = "func add(element: T): Unit\nfunc add(all!: Collection<T>): Unit"
        code = fragments.source_for(snippet(lines), {"declarations": "ArrayList<Int64>"})
        self.assertIn("recv.add(arg0)", code)
        self.assertIn("recv.add(all: arg0)", code)
        with self.assertRaises(ValueError):
            fragments.source_for(snippet(lines), {"declarations": "forged"})
        with self.assertRaises(ValueError):
            fragments.source_for(snippet(lines + "\nunknown { }"), {"declarations": "ArrayList<Int64>"})

    def test_declared_unsafe_context_is_required(self):
        code = fragments.source_for(snippet("unsafe func rawData(): Array<Byte>"), {"declarations": "String"})
        self.assertIn("unsafe func check0", code)
        self.assertIn("recv.rawData()", code)

    def test_only_same_article_dependencies(self):
        reference = snippet("package a", key="src")
        indexed = {"src": reference}
        self.assertEqual(list(fragments.dependencies(snippet("import a"), ["src"], indexed)), ["package a"])
        for doc, key in [("other", "src"), ("guide", "unknown"), ("guide", "../source:src")]:
            with self.subTest(doc=doc, key=key), self.assertRaises(ValueError):
                list(fragments.dependencies(snippet("import a", doc=doc), [key], indexed))

    def test_direct_value_checks_preserve_the_example_and_require_equal_counts(self):
        block = snippet('"a".contains("a") // true\n"a".isEmpty() // false\n')
        expected = ["true", "false"]
        source = fragments.source_for(block, {"values": expected})
        self.assertIn(block.content, source)
        self.assertIn('("a".isEmpty()) == (false)', source)
        for bad in ({"values": ["true"]}, {"values": []}, {"values": ["true", "false", "true"]},
                    {"checks": ["true"], "values": expected}, {"checks": ["true"], "static": True}):
            with self.subTest(config=bad), self.assertRaises(ValueError):
                fragments.source_for(block, bad)

    def test_runtime_is_opt_in_and_assertion_failure_is_reported(self):
        case = fragments.Case("key", "doc", "main() {}", None, False, (), "snippet", 1)
        with patch.object(examples, "run_command", return_value=result()) as runner:
            self.assertFalse(fragments.compile_case(case)["ran_assertions"])
            runner.assert_called_once()
        for failed in (result(1, "assertion 1 failed"), result(timeout=True)):
            with patch.object(examples, "run_command", side_effect=[result(), failed]):
                row = fragments.compile_case(case, run_assertions=True)
                self.assertEqual(row["status"], "FAIL")
                self.assertTrue(row["ran_assertions"])

    def test_early_success_requires_reaching_the_last_assertion(self):
        case = fragments.Case("key", "doc", "main() {}", None, False, (), "snippet", 1)
        with patch.object(examples, "run_command", return_value=result()):
            self.assertEqual(fragments.compile_case(case, run_assertions=True)["status"], "FAIL")
        completed = result()
        completed.stdout = fragments.ASSERTION_MARKER + "\n"
        with patch.object(examples, "run_command", side_effect=[result(), completed]):
            self.assertEqual(fragments.compile_case(case, run_assertions=True)["status"], "PASS")

    def test_exact_diagnostics_preserve_multiplicity_without_prescribing_order(self):
        case = fragments.Case("key", "doc", "", "first", True, (), "snippet", 0, ("other", "other"))
        for lines, expected in [
            (["first", "other"], "FAIL"),
            (["other", "first", "other"], "PASS"),
            (["first", "other", "other", "unexpected"], "FAIL"),
        ]:
            stderr = "\n".join(f"error: {line}" for line in lines)
            with patch.object(examples, "run_command", return_value=result(1, stderr)):
                self.assertEqual(fragments.compile_case(case)["status"], expected)

    def test_dependency_failures_never_count_as_expected_rejections(self):
        case = fragments.Case("key", "doc", "main() {}", "expected", True, ("package a",), "packages", 0)
        error = result(1, "error: expected")
        with patch.object(examples, "run_command", return_value=error) as runner:
            self.assertEqual(fragments.compile_case(case)["status"], "FAIL")
            runner.assert_called_once()
        with patch.object(examples, "run_command", side_effect=[result(), error]):
            self.assertEqual(fragments.compile_case(case)["status"], "PASS")


if __name__ == "__main__":
    unittest.main()
