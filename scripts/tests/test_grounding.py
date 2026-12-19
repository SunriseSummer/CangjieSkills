"""Method lookup, signature projection and training boundaries on the live catalog."""

import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import edition
import search_docs as search
from doc_search import bindings, brief, grounding, outline, relations
from doc_search.grounding_model import WEIGHTS
from doc_search.intent import unsupported_request
from maintenance import train_contracts
from maintenance.upgrade import ALL_CORPORA, LABELS, read


def lookup(query, limit=2):
    args = argparse.Namespace(domain=[], kind=[], strategy="hybrid", all_terms=False, explain=True, max_results=limit)
    return search.manifest_hits(query, search.routing_terms_for(query), args)


def cli(*args):
    script = ROOT / ".agents/skills/cangjie-coding/scripts/search_docs.py"
    return subprocess.check_output([sys.executable, "-I", "-S", "-B", script, *args], text=True, timeout=20)


class GroundingTests(unittest.TestCase):
    def test_disjoint_declarations_and_queries(self):
        prior = list(train_contracts.examples())
        for name in ALL_CORPORA:
            if name != "usage106":
                prior.extend(read(LABELS / (name + ".json")))
        rows = read(LABELS / "usage106.json")
        queries = {r["query"].strip().casefold() for r in rows}
        targets = {t for r in rows for t in r["relevant"]}
        self.assertEqual((len(rows), len(queries), len(targets)), (42, 42, 36))
        self.assertEqual(sum(not r["relevant"] for r in rows), 6)
        self.assertTrue(queries.isdisjoint(r["query"].strip().casefold() for r in prior))
        self.assertTrue(targets.isdisjoint(t for r in prior for t in r["relevant"]))

    def test_explicit_type_and_implicit_compounds(self):
        cases = [
            ("LinkedList<Int64> 目前有多少项？", "LinkedList", "size"),
            ("String 去掉末尾已知后缀", "String", "removeSuffix"),
            ("ArrayList 是否为空", "ArrayList", "isEmpty"),
            ("How do I empty a hash set in place?", "HashSet", "clear"),
            ("链式阻塞队列当前有多少个元素？", "LinkedBlockingQueue", "size"),
            ("怎样按默认内存序给 32 位有符号原子整数赋值？", "AtomicInt32", "store"),
        ]
        for q, owner, action in cases:
            with self.subTest(query=q):
                rows = list(grounding.features(q, set()))
                self.assertTrue(rows and all(len(w) == len(WEIGHTS) for _, _, w in rows))
                first = lookup(q)[0].record
                self.assertTrue(first["title"].startswith(owner))
                self.assertEqual(first["title"].rsplit(".", 1)[-1], action)
                self.assertFalse(list(grounding.features(q, {"tools"})))
        self.assertTrue(unsupported_request("乐谱上的小调"))
        self.assertFalse(unsupported_request("能否把缓冲区大小调小一点"))
        self.assertEqual(lookup("ClientBuilder 初始最大帧大小调小")[0].record["title"], "ClientBuilder.maxFrameSize")

    def test_catalog_relations_reach_the_declaring_types(self):
        from evaluation.relationships106 import catalog, chains, inherited

        types, members, results = catalog(relations.current_backend().connection())
        cases = list(inherited(types, members))
        self.assertGreaterEqual(len(cases), 591)
        self.assertEqual(len(cases), len({query for query, *_ in cases}))
        for query, target, _, _ in cases:
            with self.subTest(query=query):
                self.assertEqual(lookup(query, 1)[0].record["id"], target)

        paths = list(chains(types, members, results))
        self.assertGreaterEqual(len(paths), 974)
        self.assertEqual(len(paths), len({query for query, *_ in paths}))
        for query, expected, unwrap in paths:
            with self.subTest(query=query):
                hits = lookup(query)
                self.assertEqual([hit.record["id"] for hit in hits[:2]], expected)
                self.assertEqual("unwrap-option" in hits[1].evidence, unwrap)

    def test_base_chain_is_bounded_by_declarations_and_visibility(self):
        for query, expected in [("std.ast FuncDecl identifier", "Decl.identifier"),
                                ("FuncDecl.endPos", "Node.endPos")]:
            hit, = lookup(query)
            self.assertEqual(hit.record["title"], expected)
            self.assertIn("inherited", hit.evidence)
        for bad in ("FuncDecl.modifiers_", "FuncDecl.undocumented", "std.fs.FuncDecl.identifier"):
            self.assertFalse(bindings.bind(bad, set()))
        self.assertFalse(bindings.bind("FuncDecl.identifier", {"stdx"}))
        for sig in ("Derived <: One & Two", "Derived <: Base<T>", "Derived <: Base where T <: I"):
            self.assertFalse(relations.single_base(dict(signature=sig, title="Derived")))

    def test_dotted_lookups_require_consistent_results(self):
        query = "Regex.find.matchString"
        hits = lookup(query)
        self.assertIsNone(bindings.bind("PI std.math", set()))
        self.assertFalse(bindings.retry_hint("PI std.math"))
        self.assertEqual([h.record["id"] for h in lookup("std.regex " + query)],
                         [h.record["id"] for h in hits])
        self.assertEqual([h.record["title"] for h in hits], ["Regex.find", "MatchData.matchString"])
        self.assertIn("unwrap-option", hits[1].evidence)
        self.assertEqual([h.record["title"] for h in lookup("HttpContext.request.body")],
                         ["HttpContext.request", "HttpRequest.body"])
        for bad in ("Regex.findAll.matchString", "Regex.find.unknownMethod", "TcpServerSocket.localAddress.port"):
            self.assertEqual(lookup(bad), [])
        invalid = "Regex.findAll.matchString"
        self.assertIn("先查 `Regex.findAll`", cli("--query", invalid))
        self.assertNotIn("ordinary_use_ready", cli("--query", invalid))
        self.assertEqual(json.loads(cli("--query", invalid, "--json")), [])
        text = cli("--query", query, "--max-results", "1")
        self.assertIn("--max-results 2", text)
        self.assertNotIn("先解包", text)
        self.assertIn("先解包", cli("--query", query))
        for returns in (["foo(): Item", "foo(x: Int64): Other"], ["foo(): ?Item", "foo(x: Int64): Item"]):
            ambiguous = dict(lookup("Regex.find")[0].record, parent="a", signatures=returns)
            with patch.object(relations, "resolve", return_value=ambiguous):
                self.assertIsNone(relations.follow(dict(id="a", title="Aaa"), ["foo", "bar"], set()))

    def test_separate_owners_and_extension_packages(self):
        for query, expected in (
            ("std.fs.File.writeTo std.fs.File.readFrom", ["writeTo", "readFrom"]),
            ("std.regex MatchData.matchString Regex.find", ["matchString", "find"]),
            ("std.unicode Rune isLetter isNumber", ["isLetter", "isNumber"]),
        ):
            with self.subTest(query=query):
                self.assertEqual([h.record["title"].rsplit(".", 1)[-1] for h in lookup(query)], expected)
        self.assertIsNone(bindings.bind("std.fs File.readFrom std.regex.Regex.find", set()))
        self.assertIsNone(bindings.bind("std.unicode Rune isLetter isInvented", set()))

    def test_hints_cannot_count_as_hits_or_leak_across_filters(self):
        for query, hint in (("std.collections.ArrayList", "std.collection.ArrayList"), ("Array.sort", "std.sort.sort")):
            self.assertIn(hint, cli("--query", query))
            self.assertNotIn(hint, cli("--query", query, "--domain", "tools"))
            self.assertEqual(json.loads(cli("--query", query, "--json")), [])
        self.assertFalse(bindings.retry_hint("UnknownArray.sort"))

    def test_action_guidance_deduplicates_and_preserves_misses(self):
        calls = ("--query", "File.readFrom", "--query", "File.writeTo")
        mixed = (*calls, "--query", "Array.sort", "--query", "File.writeTo")
        text = cli(*mixed)
        self.assertIn("2 项可据签名调用，1 个问题无匹配", text)
        self.assertNotIn("可据签名调用", cli(*calls, "--explain"))
        self.assertNotIn("可据签名调用", cli("--query", "File.readFrom", "--query", "File.readFrom"))
        payload = json.loads(cli(*mixed, "--json"))
        self.assertEqual(len(payload["queries"]), 4)
        self.assertFalse(payload["queries"][2]["results"])

    def test_type_lookup_shows_constraints_without_claiming_member_hits(self):
        hit = lookup("std.sync.Mutex")[0]
        text = cli("--query", "std.sync.Mutex", "--query", "std.sync.Condition")
        self.assertIn("condition(): Condition（仅在当前线程已持有", text)
        self.assertNotIn("std.sync.class.mutex.condition", text)
        self.assertIn("必须有一个 endArray", cli("--query", "stdx.encoding.json.stream.JsonWriter"))
        with patch.object(outline, "call_constraint", return_value=""):
            plain = outline.type_outline("Mutex", hit)
        budget = len(plain.removeprefix("直接成员 "))
        self.assertEqual(outline.type_outline("Mutex", hit, budget), plain)
        self.assertIn("unlock(): Unit", plain)

    def test_outline_skips_ambiguous_or_incomplete_constraints(self):
        member = dict(lookup("Mutex.condition")[0].record)
        self.assertIn("当前线程已持有", outline.call_constraint(member))
        for change in ({"kind": "api-member-index"}, {"availability": "quarantined"},
                       {"signatures": ["f()", "f(v: Int64)"]}, {"signatures": ["name: String"]},
                       {"summary": "必须先检查。\n例外见正文。"}, {"summary": "必须" + "先" * 96}):
            self.assertFalse(outline.call_constraint(dict(member, **change)))
        hit = lookup("Mutex")[0]
        with patch.object(outline, "current_backend") as backend:
            backend.return_value.children.return_value = [member, dict(member, summary="")]
            self.assertEqual(outline.type_outline("Mutex", hit), "直接成员 condition(): Condition")

    def require_compiler(self):
        version = subprocess.check_output(["cjc", "-v"], stderr=subprocess.STDOUT, text=True, timeout=15)
        if not edition.matches_toolchain(version):
            self.skipTest(f"requires Cangjie {edition.CANGJIE}")

    @unittest.skipUnless(shutil.which("cjc"), "requires the Cangjie compiler")
    def test_unicode_groups_and_condition_ownership(self):
        self.require_compiler()
        text = cli("--query", "RegexFlag.Unicode", "--query", "Regex.findAll", "--query", "Mutex.condition")
        self.assertIn("支持 Unicode", text)
        self.assertIn("捕获组", text)
        self.assertIn("当前线程已持有", text)
        source = r"""import std.regex.{Regex, RegexFlag}
import std.sync.{IllegalSynchronizationStateException, Mutex}

main() {
    let tags = Regex(##"#([\p{L}\p{N}_-]+)"##, [RegexFlag.Unicode])
    for (item in tags.findAll("#Äpfel #仓颉9", group: true)) {
        println(item.matchString(1))
    }
    let mutex = Mutex()
    try {
        let _ = mutex.condition()
    } catch (_: IllegalSynchronizationStateException) {
        println("unlocked")
    }
    synchronized(mutex) {
        let ready = mutex.condition()
        try {
            let _ = ready.waitUntil({ => false }, timeout: Duration.Zero)
        } catch (_: IllegalArgumentException) {
            println("zero")
        }
        println(ready.waitUntil({ => true }, timeout: Duration.second))
    }
}
"""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "receivers.cj"
            path.write_text(source, encoding="utf-8")
            exe = Path(tmp) / ("receivers.exe" if sys.platform == "win32" else "receivers")
            subprocess.run(["cjc", path.name, "-o", str(exe)], cwd=tmp, check=True, timeout=60)
            result = subprocess.check_output([exe], cwd=tmp, encoding="utf-8", timeout=20)
            self.assertEqual(result.splitlines(), ["Äpfel", "仓颉9", "unlocked", "zero", "true"])

    @unittest.skipUnless(shutil.which("cjc"), "requires the Cangjie compiler")
    def test_entrypoint_string_and_collection_boundaries(self):
        self.require_compiler()
        source = """import std.collection.*
import std.sort.sort

main(args: Array<String>) {
    let text = "k::v:"
    let parts = String.fromUtf8(text.toArray()).split(":", 2)
    let values = ArrayList<Int64>()
    values.add(3)
    values.add(2)
    let array = values.toArray()
    sort(array, lessThan: { a, b => a < b })
    let table = HashMap<String, Int64>()
    table[parts[0]] = array[0]
    println(args.size)
    println(args[0])
    println(parts.size)
    println(parts[1])
    println("".split(":", 2).size)
    println("k:".split(":", 2)[1].isEmpty())
    println(table.get("k") ?? 0)
}
"""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "boundaries.cj"
            path.write_text(source, encoding="utf-8")
            exe = Path(tmp) / ("boundaries.exe" if sys.platform == "win32" else "boundaries")
            subprocess.run(["cjc", path.name, "-o", str(exe)], cwd=tmp, check=True, timeout=60)
            result = subprocess.check_output([exe, "arg"], cwd=tmp, text=True, timeout=20)
            self.assertEqual(result.splitlines(), ["1", "arg", "2", ":v:", "0", "true", "2"])

    @unittest.skipUnless(shutil.which("cjc"), "requires the Cangjie compiler")
    def test_time_import_ffi_context_and_reserved_word(self):
        self.require_compiler()
        valid = """package demo
import std.time.MonoTime
enum Flag { | On | Off }
func enabled(flag: Flag): Bool {
    match (flag) {
        case On => true
        case Off => false
    }
}
foreign func nativeCall(): Int64
public func invoke(): Int64 { unsafe { return nativeCall() } }
public func elapsed(s: MonoTime): Duration { MonoTime.now() - s }
"""
        cases = [(valid, ""), (valid.replace("unsafe { return nativeCall() }", "return nativeCall()"), "unsafe context"),
                 (valid.replace("MonoTime\n", "MonoTime\nimport std.time.Duration\n"), "not accessible"),
                 (valid.replace("invoke()", "match()"), "keyword 'match'"),
                 (valid.replace("case On => true", "case On => flag == Flag.On"), "invalid binary operator '=='")]
        for code, diagnostic in cases:
            with self.subTest(diagnostic=diagnostic), tempfile.TemporaryDirectory() as tmp:
                (Path(tmp) / "probe.cj").write_text(code, encoding="utf-8")
                result = subprocess.run(["cjc", "--diagnostic-format=noColor", "--output-type=staticlib", "probe.cj"],
                                        capture_output=True, cwd=tmp, timeout=60, text=True)
                self.assertEqual(result.returncode == 0, not diagnostic, result.stderr)
                if diagnostic:
                    self.assertIn(diagnostic, result.stderr)

    def test_field_modifiers_require_a_matching_public_declaration(self):
        text = cli("--query", "TlsClientConfig", "--query", "Position.line")
        self.assertIn("var verifyMode: CertificateVerifyMode", text)
        self.assertIn("let line: Int32", text)
        item = lookup("TlsClientConfig.verifyMode")[0].record
        sig, = item["signatures"]
        self.assertIn("`var " + sig + "`", cli("--query", "TlsClientConfig.verifyMode"))
        payload = json.loads(cli("--query", "TlsClientConfig.verifyMode", "--json"))[0]
        self.assertEqual(payload.get("signatures", [payload.get("signature")]), [sig])
        self.assertEqual(brief.field_signature(item, "other: Int64"), "other: Int64")
        self.assertEqual(brief.field_signature(dict(item, availability="quarantined"), sig), sig)
        declaration = "```cangjie role=signature\npublic var " + sig + "\n```\n"
        with patch.object(brief, "searchable_page_content", return_value=declaration * 2):
            self.assertEqual(brief.field_signature(item, sig), sig)

    def test_visible_contracts_do_not_borrow_an_overloads_failures(self):
        text = cli("--query", "Regex.find", "--query", "File.readFrom", "--query", "HttpRequest.body")
        self.assertIn("捕获组", text)
        self.assertIn("FSException", text)
        self.assertIn("并发读取", text)
        record = lookup("MatchData.matchString")[0].record
        self.assertNotIn("IllegalArgumentException", brief.reminders(record, record["signatures"]))
        self.assertFalse(brief.reminders(record, ["notDeclared()"]))
        self.assertFalse(brief.reminders(dict(record, availability="quarantined"), record["signatures"]))
        self.assertLessEqual(len(brief.reminders(record, record["signatures"], 20)), 20)


if __name__ == "__main__":
    unittest.main()
