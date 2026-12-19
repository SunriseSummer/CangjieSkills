"""Regression coverage for terse queries, member roles and per-signature disclosures."""

import argparse
from collections import defaultdict
from pathlib import Path
import re
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import search_docs
from doc_search import bindings, roles
from doc_search.backend import current_backend
from doc_search.output import hit_payload, print_manifest, rendered


def member_pairs(db):
    """One reproducible two-action query per eligible declared receiver."""
    groups = defaultdict(list)
    for title, package, member, key in db.execute("""
        SELECT t.title, t.package, a.title, a.id
        FROM documents t JOIN documents a ON a.parent_id=t.id
        WHERE t.kind='api-type' AND t.availability='documented' AND a.availability='documented'
          AND a.kind IN ('api-member','api-member-index') ORDER BY a.id
    """):
        name = re.split(r"[^A-Za-z_0-9]", title)[0]
        action = member.rsplit(".", 1)[-1]
        if re.fullmatch(r"[A-Z]\w+", name, re.ASCII) and re.fullmatch(r"[a-z_]\w*", action, re.ASCII):
            groups[package, name].append((action, key))
    for (package, owner), items in sorted(groups.items()):
        if len(items) >= 2 and len({name for name, _ in items}) == len(items):
            (first, a), (last, b) = items[0], items[-1]
            yield f"{package}.{owner} {first} {last}", [a, b]


def lookup(query, limit=2, **filters):
    args = argparse.Namespace(domain=[], kind=[], strategy="hybrid", all_terms=False, explain=True, max_results=limit)
    vars(args).update(filters)
    hits = search_docs.manifest_hits(query, search_docs.routing_terms_for(query), args, limit=None)
    return search_docs.compact_routing_hits(hits, query, limit)


class QueryBindingTests(unittest.TestCase):
    def test_two_actions_share_the_first_page_in_request_order(self):
        pairs = list(member_pairs(current_backend().connection()))
        self.assertEqual(len(pairs), 463)
        for query, expected in pairs:
            with self.subTest(query=query):
                self.assertEqual([h.record["id"] for h in lookup(query)], expected)

    def test_spacing_generic_owner_duplicates_and_budget(self):
        for q in ("std.fs File writeTo readFrom", "File.writeTo File.readFrom", "File writeTo, readFrom writeTo"):
            with self.subTest(q=q):
                hits = lookup(q)
                self.assertEqual([h.record["title"] for h in hits], ["File.writeTo", "File.readFrom"])
                self.assertNotIn("readfrom", hits[0].matched_terms)
                self.assertEqual(lookup(q, 1)[0].record, hits[0].record)
        self.assertEqual([h.record["id"].rsplit(".", 1)[-1] for h in lookup("HashMap<K, V> get add")],
                         ["get", "add"])

    def test_domain_ambiguity_and_invalid_siblings_fall_back(self):
        for q in ("Position init", "std.fs File readFrom unknownX", "File readfrom writeTo",
                  "File.readFrom Path", "std.math abs sqrt", "File readFrom Directory.walk"):
            self.assertIsNone(bindings.bind(q, set()), q)
        self.assertIsNone(bindings.bind("std.fs File writeTo", {"stdx"}))
        self.assertFalse(lookup("File readFrom writeTo", kind=["api-package"], domain=["tools"]))
        self.assertFalse(any("bound-member" in h.evidence for h in lookup("File readFrom writeTo", all_terms=True)))
        self.assertFalse(any("bound-member" in h.evidence for h in lookup("File readFrom writeTo", strategy="rules")))

    def test_partial_list_does_not_invent_members_or_override_qualified_calls(self):
        query = "File writeTo inventedOperation readFrom"
        hits = lookup(query)
        self.assertEqual([h.record["title"] for h in hits], ["File.writeTo", "File.readFrom"])
        self.assertIn("未在直接成员中找到 inventedOperation", rendered(print_manifest, hits, query))
        self.assertIsNone(bindings.bind("File.inventedOperation readFrom writeTo", set()))
        self.assertIsNone(bindings.bind("File readFrom Missing.writeTo writeTo", set()))
        self.assertIsNone(bindings.bind("std.fs File.fake readFrom writeTo", set()))
        self.assertIsNone(bindings.bind("File unknown1 readFrom unknown2 writeTo", set()))

    def test_packages_list_only_their_own_documented_symbols_in_a_bounded_space(self):
        from doc_search.outline import package_outline

        db = current_backend().connection()
        packages = list(db.execute("SELECT package FROM documents WHERE kind='api-package'"))
        self.assertEqual(len(packages), 53)
        for (name,) in packages:
            with self.subTest(name=name):
                hit, = lookup(name)
                self.assertEqual(hit.record["id"], name)
                text = package_outline(name, hit)
                self.assertTrue(text.startswith("包内声明 "))
                self.assertLessEqual(len(text), 540)
                self.assertFalse(package_outline(name + " extra", hit))
        stream = "stdx.encoding.json.stream"
        text = package_outline(stream, lookup(stream)[0])
        self.assertIn("JsonDeserializable", text)
        self.assertNotIn("JsonObject", text)
        self.assertFalse(lookup(stream, domain=["tools"]))

    def test_bound_types_and_package_functions(self):
        query = "stdx.compress.zlib CompressOutputStream DecompressInputStream"
        hits = lookup(query)
        text = rendered(print_manifest, hits, query)
        self.assertEqual(text.count("直接成员"), 2)
        self.assertNotIn("did not match", text)
        funcs = lookup("stdx.encoding.hex fromHexString toHexString")
        self.assertEqual([h.record["title"].split("(")[0] for h in funcs], ["fromHexString", "toHexString"])
        self.assertTrue(all(hit_payload(h)["ordinary_use_ready"] for h in funcs))

    def test_ownerless_method_list_preserves_unique_families_and_rejects_ambiguity(self):
        for package, actions in (("std.binary", ["writeBigEndian", "readBigEndian"]),
                                 ("std.overflow", ["saturatingAdd", "wrappingAdd"]),
                                 ("std.unicode", ["isLetter", "isNumber"])):
            query = " ".join([package, *actions])
            hits = lookup(query)
            self.assertEqual([h.record["title"].rsplit(".", 1)[-1] for h in hits], actions)
            self.assertTrue(all("package-members" in h.evidence for h in hits))
            self.assertFalse(bindings.bind(query, {"stdx"}))
            if package == "std.binary":
                self.assertTrue(all(h.record["kind"] == "api-member-index" for h in hits))
        self.assertIsNone(bindings.bind("std.convert parse tryParse", set()))
        self.assertIsNone(bindings.bind("std.unicode isNumber notReal", set()))

    def test_qualified_question_uses_verified_receiver_and_keeps_guide_requests(self):
        ask = "std.regex.Regex 如何查找第一个匹配？"
        self.assertIsNotNone(bindings.question(ask, set()))
        self.assertEqual(lookup(ask, 1)[0].record["title"], "Regex.find")
        self.assertIsNone(bindings.question(ask, {"stdx"}))
        self.assertIsNone(bindings.question(ask.replace("regex", "fs"), set()))
        self.assertIsNone(bindings.question(ask + "需要示例", set()))

    def test_exact_type_id_keeps_its_outline_and_result_cap_is_not_a_typo(self):
        key = "stdx.encoding.json.stream.class.jsonwriter"
        rows = lookup(key)
        self.assertEqual([hit.record["id"] for hit in rows], [key])
        self.assertIn("writeName(", rendered(print_manifest, rows, key))
        self.assertFalse(lookup(key, domain=["tools"]))
        q = "File readFrom writeTo"
        shown = rendered(print_manifest, lookup(q, 1), q, omitted=1)
        self.assertIn("--max-results 2", shown)
        self.assertNotIn("did not match", shown)

    def test_qualified_constructor_family_cannot_hide_an_extension(self):
        q = "std.math.numeric.Decimal 中哪个成员可以尝试通过规定格式字符串构建 Decimal 结构体？"
        self.assertIsNone(bindings.question(q, {"std"}))
        for limit in (1, 5):
            self.assertEqual(lookup(q, limit, domain=["std"])[0].record["id"],
                             "std.math.numeric.struct.decimal.tryparse")

    def test_clear_role_and_competing_constraints(self):
        for query, title in (("std.sync.Condition 如何唤醒全部等待的线程", "Condition.notifyAll"),
                             ("FuncType 节点的右括号怎么获取", "FuncType.rParen"),
                             ("Directory 如何列出某个路径下的子项并返回文件信息数组？", "Directory.readFrom")):
            with self.subTest(query=query):
                self.assertEqual(lookup(query, 1)[0].record["title"], title)
                self.assertEqual(lookup(query, 5)[0].record["title"], title)
        self.assertIsNone(roles.target("left brace and right brace", "lBrace"))
        self.assertIsNone(roles.target("not all waiting threads", "notify"))
        self.assertIsNone(roles.target("判断大写或小写", "toLower"))

    def test_individual_overload_notes_never_replace_page_wide_advice(self):
        query = "HashMap.add"
        hit, = lookup(query, 1)
        payload = hit_payload(hit)
        notes = payload["signature_summaries"]
        self.assertEqual(list(notes), payload["signatures"])
        self.assertIn("集合", notes["add(all!: Collection<(K, V)>): Unit"])
        self.assertNotIn("集合", notes["add(key: K, value: V): Option<V>"])
        text = rendered(print_manifest, [hit], query)
        self.assertEqual(text.count("集合"), 1)
        specific = hit_payload(lookup("Array.copyTo", 1)[0])
        self.assertIn("四参数", specific["summary"])
        self.assertNotIn("signature_summaries", specific)


if __name__ == "__main__":
    unittest.main()
