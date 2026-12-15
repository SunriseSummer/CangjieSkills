"""Regression checks for call synthesis and the diagnostic-to-declaration map."""
import shutil
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts/validation"))
from check_api_calls import Case, compile_package, expression, split_params


class ProbeTests(unittest.TestCase):
    def test_named_parameter_and_default(self):
        code = expression("public func add(v: T, at!: Int64 = 0): Unit", "ArrayList<Int64>", False)
        self.assertIn("recv.add(arg0, at: arg1)", code)
        self.assertNotIn("= 0", code)

    def test_nested_types(self):
        self.assertEqual(split_params("a: Map<String, (Int64, Bool)>, b: (Int64) -> Unit"),
                         ["a: Map<String, (Int64, Bool)>", "b: (Int64) -> Unit"])
        code = expression("public static func f(a: Int64): (Bool, Int64)", "Example", False)
        self.assertIn(": (Bool, Int64) { Example.f(arg0) }", code)

    def test_rejects_unsafe_or_embedded_code(self):
        for text in ("public unsafe func f(): Unit", "func f(): Unit { dangerous() }"):
            with self.assertRaises(ValueError):
                expression(text, "Example", False)

    @unittest.skipUnless(shutil.which("cjc"), "requires Cangjie SDK")
    def test_compiler_detects_invalid_call_and_rechecks_neighbors(self):
        probes = [Case(str(i), 1, sig, expression(sig, "ArrayList<Int64>", False))
                  for i, sig in enumerate(("public prop size: Int64",
                                           "public func missingMethod(): Unit",
                                           "public func add(v: T): Unit",
                                           "public prop size: String"))]
        compile_package("std.collection", probes, None)
        self.assertEqual([bool(p.error) for p in probes], [False, True, False, True])


if __name__ == "__main__":
    unittest.main()
