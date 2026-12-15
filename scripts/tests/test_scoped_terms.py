"""Check term coverage reported by scoped API lookups."""

import json
import subprocess
import sys
import unittest
from pathlib import Path

CLI = Path(__file__).resolve().parents[1] / "search_docs.py"


def search(*args):
    return subprocess.check_output(
        [sys.executable, "-I", "-B", str(CLI), *args], encoding="utf-8", timeout=30
    )


class ScopedTermsTests(unittest.TestCase):
    def test_qualified_member_reports_package_signature_and_summary_terms(self):
        query = "std.fs.File.readFrom Path 读取文件"
        hit, = json.loads(search("--query", query, "--json"))
        self.assertEqual(hit["id"], "std.fs.class.file.readfrom")
        self.assertEqual(hit["evidence"], ["qualified-declaration"])
        self.assertEqual(hit["matched_terms"], ["std", "fs", "file", "readfrom", "path", "读取文件"])
        self.assertNotIn("did not match", search("--query", query))

    def test_unmatched_term_is_still_reported_for_reused_member(self):
        query = "std.fs.File.readFrom"
        output = search("--query", query, "--query", query + " Path unsupportedSuffix")
        self.assertEqual(output.count("did not match"), 1)
        self.assertIn("did not match query term(s): unsupportedsuffix;", output)

    def test_receiver_and_quote_report_terms_from_the_matched_declaration(self):
        query = "std.ast.TokenKind 构造一个表示 Java String 字面量的枚举实例。"
        hit, = json.loads(search("--query", query, "--json"))
        self.assertEqual(hit["id"], "std.ast.enum.tokenkind.value-jstring_literal")
        self.assertEqual(hit["evidence"], ["receiver-and-quote"])
        self.assertTrue({"std", "ast", "tokenkind", "java", "string"} <= set(hit["matched_terms"]))
        self.assertNotIn("did not match", search("--query", query))


if __name__ == "__main__":
    unittest.main()
