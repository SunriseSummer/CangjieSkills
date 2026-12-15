"""Regression checks for call synthesis and the diagnostic-to-declaration map."""

import shutil
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts/validation"))
from check_api_calls import Case, compile_macros, compile_package, expression, split_params, synthesize

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "api_types"))
from check_types import probe


class ProbeTests(unittest.TestCase):
    def test_named_parameter_and_default(self):
        code = expression("public func add(v: T, at!: Int64 = 0): Unit", "ArrayList<Int64>", False)
        self.assertIn("recv.add(arg0, at: arg1)", code)
        self.assertNotIn("= 0", code)

    def test_nested_types(self):
        self.assertEqual(
            split_params("a: Map<String, (Int64, Bool)>, b: (Int64) -> Unit"),
            ["a: Map<String, (Int64, Bool)>", "b: (Int64) -> Unit"],
        )
        code = expression("public static func f(a: Int64): (Bool, Int64)", "Example", False)
        self.assertIn(": (Bool, Int64) { Example.f(arg0) }", code)

    def test_rejects_unsafe_or_embedded_code(self):
        for text in ("public unsafe func f(): Unit", "func f(): Unit { dangerous() }"):
            with self.assertRaises(ValueError):
                expression(text, "Example", False)

    def test_literals_and_function_defaults_stay_out_of_probes(self):
        decl = (
            "func send(delimiter!: Rune = ',', mapper!: (String) -> Int64 = {x => count(x, 1)}): Unit"
        )
        code = expression(decl, "", False)
        self.assertEqual(
            code, "(arg0: Rune, arg1: (String) -> Int64): Unit { send(delimiter: arg0, mapper: arg1) }"
        )
        for bad in ("v: Map<A, B", "v: Int64]", "v: Rune = 'x", "v: Array<A)"):
            with self.assertRaises(ValueError):
                split_params(bad)

    def test_constructors_variants_and_unary_operators(self):
        self.assertIn("Box(arg0)", expression("public Box(private let x: String)", "Box", False))
        self.assertIn("Option<Int64>.Some(arg0)", expression("Some(T)", "Option<Int64>", True))
        self.assertIn("!recv", expression("public operator func !(): BigInt", "BigInt", False))
        self.assertIn("recv(arg0)", expression("operator func () (n: Int64): Bool", "Check", False))
        self.assertIn("startFrom: arg0", expression("func parse(startFrom !: Int64): Unit", "", False))

    def test_interface_dispatch_and_exact_visitor_override(self):
        visitor = Case("visitor", 1, "protected open func visit(_: Node): Unit")
        parent = {"id": "std.ast.class.visitor", "title": "Visitor", "kind": "api-type"}
        synthesize(visitor, "std.ast", parent, "")
        self.assertIn("override func visit(arg0: Node): Unit { super.visit(arg0) }", visitor.source(0))
        big = Case("read", 1, "static func readBigEndian(buffer: Array<UInt8>): T")
        parent = {
            "id": "std.binary.interface.bigendianorder",
            "title": "BigEndianOrder<T>",
            "kind": "api-type",
        }
        synthesize(big, "std.binary", parent, "")
        self.assertIn("where Receiver <: BigEndianOrder<Receiver>", big.code)
        self.assertIn("Receiver.readBigEndian(arg0)", big.code)

    def test_no_free_form_receiver_or_unreviewed_macros(self):
        with self.assertRaises(ValueError):
            expression("func f(): Unit", "Name { bad() }", False)
        with self.assertRaises(ValueError):
            compile_macros([Case("unknown", 1, "@NoReviewedFixture")])
        with self.assertRaises(ValueError):
            probe("Interface { arbitrary() }")

    def test_terminal_type_uses_every_base(self):
        code = probe("IOStream <: InputStream & OutputStream")
        self.assertIn("base0: InputStream = v", code)
        self.assertIn("base1: OutputStream = v", code)

    @unittest.skipUnless(shutil.which("cjc"), "requires Cangjie SDK")
    def test_mock_method_type_parameters_and_receiver_constraints(self):
        cases = [
            Case("match", 1, sig, expression(sig, "TypedMatcher<Int64>", False))
            for sig in ("public func value(): T", "public func value<T>(): T")
        ]
        compile_package("std.unittest.mock", cases, None)
        self.assertFalse(cases[0].error)
        self.assertIn("non-generic function", cases[1].error)

        selectors = (
            "MethodActionSelector<Unit>",
            "GetterActionSelector<Unit>",
            "MethodActionSelector<Int64>",
        )
        calls = []
        for receiver in selectors:
            sig = f"public func returns(): CardinalitySelector<{receiver}>"
            calls.append(Case(receiver, 1, sig, expression(sig, receiver, False)))
        compile_package("std.unittest.mock", calls, None)
        self.assertFalse(calls[0].error)
        for case in calls[1:]:
            self.assertIn("missing argument", case.error)

    @unittest.skipUnless(shutil.which("cjc"), "requires Cangjie SDK")
    def test_compiler_detects_invalid_call_and_rechecks_neighbors(self):
        probes = [
            Case(str(i), 1, sig, expression(sig, "ArrayList<Int64>", False))
            for i, sig in enumerate(
                (
                    "public prop size: Int64",
                    "public func missingMethod(): Unit",
                    "public func add(v: T): Unit",
                    "public prop size: String",
                )
            )
        ]
        compile_package("std.collection", probes, None)
        self.assertEqual([bool(p.error) for p in probes], [False, True, False, True])


if __name__ == "__main__":
    unittest.main()
