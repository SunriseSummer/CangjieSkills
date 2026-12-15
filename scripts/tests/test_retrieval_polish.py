"""Black-box retrieval checks for precise calls, disambiguation and uncertainty."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import unittest


SEARCH = Path(__file__).resolve().parents[1] / "search_docs.py"


def search(*queries: str, extra: tuple[str, ...] = ()) -> list[list[dict]]:
    command = [sys.executable, str(SEARCH), "--json", *extra]
    for query in queries:
        command.extend(("--query", query))
    process = subprocess.run(command, check=True, capture_output=True, timeout=30)
    result = json.loads(process.stdout)
    if "--view" in extra:
        return [result["pages"]]
    if len(queries) == 1:
        return [result]
    return [item["results"] for item in result["queries"]]


class PrecisionTests(unittest.TestCase):
    def test_distinguish_case_sensitive_properties_from_methods(self):
        for bits in (16, 32, 64):
            for bound in ("Min", "Max"):
                prop = f"Float{bits}.{bound}"
                method = f"Float{bits}.{bound.lower()}"
                a, b, c = search(prop, method, prop + " 用途是什么？")
                self.assertEqual([r["title"] for r in a], [prop])
                self.assertEqual([r["title"] for r in b], [method])
                self.assertEqual(c[0]["id"], a[0]["id"])
                self.assertNotIn(b[0]["id"], {r["id"] for r in c})

    def test_verbatim_title_expansion_and_explicit_package(self):
        prop, method = search("Float64.Max", "Float64.max", extra=("--view", "leaves"))[
            0
        ]
        self.assertEqual(
            {prop["title"], method["title"]}, {"Float64.Max", "Float64.max"}
        )
        for name in ("std.math", "std.math.numeric"):
            (declarations,) = search(name + ".sqrt")
            self.assertEqual({hit["package"] for hit in declarations}, {name})

    def test_instantiation_extension_and_macro(self):
        cases = {
            "std.collection.HashMap<String,Array<Int64>>.get": "std.collection.class.hashmap.get",
            "std.unittest.testmacro.@AssertThrows": "std.unittest.testmacro.macro.assertthrows",
            "std.collection.HashMap.invalid": None,
            "Float64.writeLittleEndian": "std.binary.interface.littleendianorder.writelittleendian.",
            "BigEndianOrder.readBigEndian": "std.binary.interface.bigendianorder.readbigendian",
        }
        for (query, expected), result in zip(
            cases.items(), search(*cases), strict=True
        ):
            with self.subTest(query=query):
                if expected is None:
                    self.assertEqual(result, [])
                else:
                    self.assertEqual(len(result), 1)
                    self.assertTrue(result[0]["id"].startswith(expected))

    def test_batch_deduplication_keeps_query_specific_confidence(self):
        typo = "ArrayList.revrse"
        exact = "ArrayList.reverse"
        for first, second in ((exact, typo), (typo, exact)):
            a, b = search(first, second)
            self.assertEqual(a[0]["id"], b[0]["id"])
            self.assertEqual(first, b[0]["reused_from_query"])
            confirmed, suggestion = (a, b) if first == exact else (b, a)
            self.assertTrue(confirmed[0]["ordinary_use_ready"])
            self.assertTrue(suggestion[0]["spelling_suggestion"])
            self.assertNotIn("ordinary_use_ready", suggestion[0])

    def test_unknown_calls_and_foreign_ecosystems_are_not_supported(self):
        for result in search(
            "如何调用 ArrayList.removeAndTransfer()？",
            "Do I need Java ArrayList.contains to do this?",
            "std.net.TcpSocket.reverse",
            "std.unittest.testmacro.@NonexistentAssertion",
        ):
            self.assertEqual(result, [])

    def test_arithmetic_policy_and_operation_are_composed(self):
        cases = {
            "How to perform saturating addition without overflow?": "saturatingAdd",
            "如何计算饱和乘法？": "saturatingMul",
            "如何进行 checked 乘法？": "checkedMul",
        }
        for (query, method), result in zip(cases.items(), search(*cases), strict=True):
            with self.subTest(query=query):
                self.assertTrue(result[0]["title"].endswith("." + method))

    def test_signed_width_in_overloaded_function(self):
        for width in (16, 32, 64):
            for sign, prefix in (("signed", "Int"), ("unsigned", "UInt")):
                query = f"std.math.gcd for {sign} {width}-bit arguments?"
                dtype = f"{prefix}{width}"
                with self.subTest(query=query):
                    self.assertEqual(
                        search(query)[0][0]["title"], f"gcd({dtype}, {dtype})"
                    )

    def test_global_function_and_conflicting_domain(self):
        positive, unknown = search(
            "What does fromBase64String expect?",
            "如何调用 myFakeFunction() 接口？",
        )
        self.assertEqual(positive[0]["title"], "fromBase64String(String)")
        self.assertFalse(unknown)
        query = "What does cjdb breakpoint list mean?"
        self.assertTrue(search(query, extra=("--domain", "tools"))[0])
        self.assertFalse(search(query, extra=("--domain", "examples"))[0])

    def test_paraphrases_are_grounded_in_knowledge_titles(self):
        cases = {
            "如何让两个变量互换？": "多元赋值",
            "两个集合的公共元素怎么求？": "交集",
            "任务完成后递减计数器，直到归零": "SyncCounter",
            "How is a lambda return type inferred?": "返回类型推断",
        }
        for (query, label), result in zip(
            cases.items(), search(*cases, extra=("--domain", "language")), strict=True
        ):
            with self.subTest(query=query):
                self.assertTrue(any(label in item["title"] for item in result), result)


if __name__ == "__main__":
    unittest.main()
