"""Regression checks for the contract model, its training boundary and overload display."""
import argparse
import math
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import edition
import search_docs as search
from doc_search.contract_model import TREES
from doc_search.output import hit_payload
from maintenance import train_contracts
from maintenance.upgrade import ALL_CORPORA, LABELS, read


def lookup(query, limit=1, **filters):
    args = argparse.Namespace(domain=[], kind=[], strategy="hybrid", all_terms=False, explain=True, max_results=limit)
    vars(args).update(filters)
    return search.manifest_hits(query, search.routing_terms_for(query), args)


class ContractTests(unittest.TestCase):
    def test_separate_targets_and_queries(self):
        def inventory(rows):
            return ({r["query"].strip().casefold() for r in rows}, {t for r in rows for t in r["relevant"]})

        prior = [*train_contracts.training.examples()]
        for name in ALL_CORPORA:
            if name not in ("contracts106", "integration106", "calls106"):
                prior.extend(read(LABELS / (name + ".json")))
        dev, held = (read(LABELS / name) for name in ("contracts-dev106.json", "contracts106.json"))
        self.assertEqual(list(train_contracts.examples()), [*train_contracts.training.examples(), *dev])
        integration = read(LABELS / "integration106.json")
        self.assertEqual((len(integration), len(inventory(integration)[1])), (64, 56))
        calls = read(LABELS / "calls106.json")
        self.assertEqual((len(calls), len(inventory(calls)[1])), (42, 36))
        for rows in (dev, held, integration, calls):
            queries, targets = inventory(rows)
            others, occupied = inventory(prior)
            self.assertEqual(len(queries), len(rows))
            self.assertEqual(len(targets), sum(bool(r["relevant"]) for r in rows))
            self.assertTrue(queries.isdisjoint(others))
            self.assertTrue(targets.isdisjoint(occupied))
            prior.extend(rows)

    def test_contrast_requires_evidence_and_respects_direction(self):
        from doc_search.constraints import building, contrast

        self.assertFalse(building("without creating a file"))
        self.assertFalse(contrast("minimum and maximum")[0])
        self.assertFalse(contrast("读写文件")[0])
        self.assertEqual(contrast("不换行")[0], contrast("without a line break")[0])
        self.assertNotEqual(contrast("不换行")[0], contrast("追加换行")[0])
        self.assertEqual(contrast("bitwise OR")[0], ("fetchor",))
        self.assertEqual(contrast("按位异或")[0], ("fetchxor",))
        self.assertEqual(contrast("按位与")[0], ("fetchand",))
        for q, method in (("怎样用 StringWriter 输出一个 UInt16 值并追加换行？", "writeln"),
                          ("怎么把 Int64 值按小端序写进 UInt8 数组里？", "writeLittleEndian"),
                          ("把 Int64 字面量字符串解析为整数，想让格式错误直接抛异常，该用哪个方法？", "parse")):
            with self.subTest(query=q):
                top = lookup(q)[0].record
                self.assertIn(method + "(", top["signature"])
                self.assertEqual(top["id"], lookup(q, 5)[0].record["id"])

    def test_fluent_outline_keeps_parameters_and_distinct_returns(self):
        from doc_search.outline import compact, type_outline

        text = type_outline("ServerBuilder", lookup("ServerBuilder")[0])
        self.assertIn("以下方法均返回 ServerBuilder", text)
        self.assertIn("build(): Server", text)
        self.assertIn("logger(", text)
        self.assertLessEqual(len(text), 905)
        self.assertEqual(compact(["x(): A", "y(v: Int8): A", "z(): B"], "A", 10), "")

    def test_a_reference_in_a_signature_does_not_prove_the_import_path(self):
        from doc_search.outline import declared_type

        query = "std.math.numeric.RoundingMode"
        hits = lookup(query)
        expected = "std.math.RoundingMode"
        self.assertIn(expected, search.rendered(search.print_manifest, hits, query))
        groups = [(query, [], hits), ("std.math.numeric", [], hits), (query, [], hits)]
        rows = [group["results"][0] for group in search.batch_match_payload(groups)]
        self.assertEqual([row.get("type_declared_as") for row in rows], [expected, None, expected])
        self.assertEqual(rows[2]["reused_from_query"], query)
        for text in ("std.math.numeric.Position", "std.math.numeric.Decimal", "std.math.numeric.Unknown",
                     "std.math.numeric.RoundingMode.HalfUp", "std.math.numeric.round"):
            self.assertFalse(declared_type(text, hits))
        self.assertFalse(declared_type(query, []))
        self.assertFalse(declared_type(expected, lookup(expected)))

    def test_conditional_extension_is_visible_on_the_member(self):
        query = "std.io.BufferedInputStream.isClosed"
        member = lookup(query)[0]
        condition = hit_payload(member)["conditional_extension"]
        self.assertIn("where T <: Resource", condition)
        self.assertIn(condition, search.rendered(search.print_manifest, [member], query))
        self.assertNotIn("conditional_extension", hit_payload(lookup("std.io.BufferedInputStream.readByte")[0]))

    @unittest.skipUnless(shutil.which("cjc"), "requires the Cangjie compiler")
    def test_resource_constraint_is_required_for_closed_state(self):
        version = subprocess.check_output(["cjc", "-v"], stderr=subprocess.STDOUT, text=True, timeout=15)
        if not edition.matches_toolchain(version):
            self.skipTest(f"requires Cangjie {edition.CANGJIE}")
        with tempfile.TemporaryDirectory() as tmp:
            for bound in ("InputStream", "InputStream & Resource"):
                source = ("package conditional\nimport std.io.{BufferedInputStream, InputStream}\n"
                          "public func closed<T>(stream: BufferedInputStream<T>): Bool where T <: "
                          + bound + " { return stream.isClosed() }\n")
                (Path(tmp) / "condition.cj").write_text(source, encoding="utf-8")
                result = subprocess.run(["cjc", "--diagnostic-format=noColor", "--output-type=staticlib",
                                         "condition.cj", "-o", "libcondition.a"], cwd=tmp, text=True,
                                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60)
                if bound == "InputStream":
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn("'isClosed' is not a member", result.stdout)
                else:
                    self.assertEqual(result.returncode, 0, result.stdout)
                    self.assertNotIn("warning:", result.stdout)

    def test_model_schema(self):
        rows, _ = train_contracts.prepare(read(LABELS / "contracts-dev106.json")[0])
        self.assertLessEqual(len(rows), 64)
        self.assertTrue(TREES)
        for splits, leaves in TREES:
            self.assertEqual(len(leaves), 1 << len(splits))
            self.assertTrue(all(map(math.isfinite, leaves)))
            self.assertTrue(all(0 <= i < len(rows[0]) and math.isfinite(t) for i, t in splits))

    def test_receiver_and_argument_are_distinct(self):
        q = "Int16 要怎么写进 Hasher 组合哈希？"
        top = lookup(q)[0]
        self.assertIn("write(value: Int16)", top.record["signature"])
        self.assertEqual(top.record["parent"], lookup("Hasher.write")[0].record["id"])
        self.assertTrue(any(s.startswith("contract-gap=") for s in top.evidence))
        page = lookup(q, 5)
        self.assertEqual(top.record["id"], page[0].record["id"])
        self.assertEqual(len({x.record["id"] for x in page}), len(page))
        for args in (dict(domain=["tools"]), dict(kind=["api-type"]), dict(strategy="rules"), dict(all_terms=True)):
            for hit in lookup(q, 5, **args):
                self.assertFalse(any(s.startswith("contract-") for s in hit.evidence))
        self.assertEqual(lookup("std.core.Hasher.writeExactlyOnce"), [])

    def test_unconstrained_family_does_not_claim_an_arbitrary_contract(self):
        q = "StringBuilder.append"
        hit = lookup(q)[0]
        payload = hit_payload(hit)
        self.assertEqual(payload["kind"], "api-member-index")
        self.assertNotIn("focused_contracts", payload)
        self.assertNotIn("ordinary_use_ready", payload)
        self.assertNotEqual(payload["summary"], hit.record["summary"])
        text = search.rendered(search.print_manifest, [hit], q)
        self.assertIn("append(b: Bool)", text)
        self.assertNotIn(hit.record["summary"], text)
        self.assertNotIn("exact overload", text)
        self.assertIn("append(n: Float32)", lookup("StringBuilder 追加 Float32 字符串表示")[0].record["signature"])
