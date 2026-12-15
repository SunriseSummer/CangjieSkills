#!/usr/bin/env python3
"""Regression and differential tests for the SQLite release backend."""

from __future__ import annotations

import hashlib
import json
import os
import re
from contextlib import closing
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


SCRIPT_DIR = Path(__file__).resolve().parent
DEV_ROOT = SCRIPT_DIR.parents[1]
SKILL_ROOT = DEV_ROOT / ".agents" / "skills" / "cangjie-coding"
DATABASE = SKILL_ROOT / "references" / "knowledge.sqlite3"
RELEASE_SEARCH = SKILL_ROOT / "scripts" / "search_docs.py"
EVALUATION_QUERIES = SCRIPT_DIR / "data" / "retrieval-evaluation-queries.json"
DOCUMENT_COUNT = 7624

sys.dont_write_bytecode = True
sys.path.insert(0, str(SKILL_ROOT / "scripts"))
import search_docs
from doc_search.sqlite_backend import SQLiteBackend
sys.path.insert(0, str(SCRIPT_DIR.parent / "maintenance"))
import knowledge


def run_search(script: Path, arguments: list[str]) -> subprocess.CompletedProcess[str]:
    environment = os.environ.copy()
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    return subprocess.run(
        [sys.executable, str(script), *arguments],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=environment,
        timeout=60,
        check=False,
    )


class KnowledgeDatabaseTests(unittest.TestCase):
    def test_standard_project_layout_and_root_build_entrypoint(self) -> None:
        self.assertFalse((DEV_ROOT / ".skills-dev-utils").exists())
        self.assertFalse((DEV_ROOT / "cangjie-coding").exists())
        self.assertFalse((DEV_ROOT / "assets").exists())
        self.assertTrue(EVALUATION_QUERIES.is_file())
        self.assertTrue((DEV_ROOT / "README.md").is_file())
        self.assertTrue((DEV_ROOT / "build.py").is_file())
        completed = subprocess.run(
            [sys.executable, str(DEV_ROOT / "build.py"), "--check"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            check=False,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertIn("database_sha256=", completed.stdout)
        self.assertFalse((SKILL_ROOT / "scripts" / "__pycache__").exists())

    def test_single_authoritative_database(self):
        self.assertFalse((DEV_ROOT/'references').exists())
        self.assertEqual(list((SKILL_ROOT/'references').iterdir()), [DATABASE])
        before = hashlib.sha256(DATABASE.read_bytes()).digest()
        subprocess.run([sys.executable, DEV_ROOT/'build.py', '--check'], check=True, capture_output=True)
        self.assertEqual(before, hashlib.sha256(DATABASE.read_bytes()).digest())
        with closing(knowledge.connect()) as db:
            self.assertEqual(knowledge.check(db), DOCUMENT_COUNT)
            meta = dict(db.execute("SELECT * FROM meta"))
            self.assertEqual(meta["stdx_version"], "1.0.6.1")
            self.assertEqual(meta["import_stage"], "official")
            self.assertIsNone(db.execute("""SELECT id FROM documents d WHERE
                revision != 1 + (SELECT count(*) FROM history h WHERE h.doc_id=d.id)
                LIMIT 1""").fetchone())
            self.assertEqual(db.execute("SELECT count(*) FROM documents WHERE kind='api-package'").fetchone()[0],53)

    def test_official_inventory_and_signature_contracts(self):
        inventory = DEV_ROOT/'scripts/maintenance/sources106.json'
        with closing(knowledge.connect()) as db:
            self.assertEqual(dict(db.execute('SELECT url,sha256 FROM sources')),
                             json.loads(inventory.read_text(encoding='utf-8')))
            missing = db.execute("""SELECT id FROM documents d WHERE kind IN
                     ('api-member','api-type','api-extension','api-package')
                     AND NOT EXISTS (SELECT 1 FROM evidence e WHERE e.doc_id=d.id)""").fetchall()
            self.assertEqual(missing, [])
            self.assertEqual(db.execute("""SELECT count(*) FROM evidence
                  WHERE relation in ('declaration','heading')""").fetchone()[0],7842)
            expected = {(r[0],r[1]):(r[2],r[3]) for r in db.execute("SELECT * FROM api_contracts")}
            self.assertEqual(len(expected),6657)
            for doc,body in db.execute("SELECT id,body FROM documents WHERE kind='api-member'"):
                blocks = re.findall(r'^```cangjie role=signature\n(.*?)^```',body,re.M | re.S)
                self.assertTrue(blocks,doc)
                for i, sig in enumerate(blocks):
                    digest,exceptions = expected.pop((doc,i))
                    self.assertEqual(digest,hashlib.sha256(sig.strip().encode()).hexdigest(),doc)
                    for exception in exceptions.split():
                        self.assertIn(exception, body, doc)
            self.assertFalse(expected)

    def test_quarantined_symbols_never_marked_ready(self):
        with closing(knowledge.connect()) as db:
            ids=[r[0] for r in db.execute("SELECT id FROM documents WHERE availability='quarantined'")]
            self.assertEqual(len(ids),5)
        for doc in ids:
            result = run_search(RELEASE_SEARCH, ['--query',doc,'--json'])
            self.assertEqual(result.returncode,0,result.stderr)
            item=next(item for item in json.loads(result.stdout) if item['id']==doc)
            self.assertEqual(item["availability"],"quarantined")
            self.assertFalse(item.get("ordinary_use_ready"))
            self.assertNotIn("signature",item)
            self.assertNotIn("signatures",item)

    def test_corrected_declarations_and_compact_contract_agree(self):
        changes=json.loads((DEV_ROOT/"tests/api_calls/corrections.json").read_text(encoding="utf-8"))
        with closing(knowledge.connect()) as db:
            for change in changes:
                doc=change["doc_id"]
                body,sig,sigs=db.execute("SELECT body,signature,signatures FROM documents WHERE id=?",(doc,)).fetchone()
                blocks = re.findall(r'^```cangjie role=signature\n(.*?)^```',body,re.M | re.S)
                self.assertEqual(blocks[change["ordinal"]].strip(),change["new"],doc)
                short=re.sub(r'\b(?:public|func|prop) ', '', change["new"])
                self.assertIn(short,[sig,*json.loads(sigs)],doc)

    def test_generic_extension_declarations_agree_with_owner(self):
        with closing(knowledge.connect()) as db:
            for n in (4, 5):
                owner = f"std.unittest.prop_test.struct.tuplewrapper{n}"
                title, sig, body = db.execute("""SELECT title,signature,body FROM documents
                        WHERE parent_id=? AND kind='api-extension' AND title LIKE '%Equatable%'""",
                        (owner,)).fetchone()
                self.assertEqual(title, sig)
                self.assertIn(sig, body)
                self.assertIn(sig, db.execute("SELECT body FROM documents WHERE id=?", (owner,)).fetchone()[0])
            self.assertIsNone(db.execute("""SELECT id FROM documents
                           WHERE instr(body,'option<T>') OR instr(signature,'option<T>') LIMIT 1""").fetchone())

    def test_import_errata(self):
        with closing(knowledge.connect()) as db:
            checks = [
                ('std.core.struct.array.clone','同一对象'),
                ('std.core.struct.array.get','静态判定'),
                ('std.process.class.process.prop-usertime','用户态'),
                ('std.process.class.process.prop-systemtime','系统态'),
                ('std.ast.struct.token.addposition','column: Int32'),
                ('std.collection.class.treeset.backward','inclusive!'),
                ('std.ast.enum.tokenkind.operator-ne','不相等'),
                ('std.unittest.mock.class.mockframework.closesession','关闭当前会话'),
                ('tools.cjc.experimental','invalid option'),
                ('examples.cli-process.command-line-arguments','1.0.6'),
            ]
            for doc, marker in checks:
                text = db.execute("SELECT body FROM documents WHERE id=?",(doc,)).fetchone()[0]
                self.assertIn(marker,text,doc)

    def test_rollback_and_index_repair(self):
        with tempfile.TemporaryDirectory() as root:
            path=Path(root)/'working.db'
            shutil.copy2(DATABASE,path)
            with closing(knowledge.connect(path,writable=True)) as db:
                row = dict(db.execute("SELECT * FROM documents WHERE id='std.collection.class.arraylist.reverse'").fetchone())
                history_size = db.execute("SELECT count(*) FROM history").fetchone()[0]
                def change(body):
                    return knowledge.update_document(db,row['id'],revision=row['revision'],reason='test',
                         title=row['title'],summary=row['summary'],body=body)
                with self.assertRaises(ValueError):
                    change(row['body'].replace("func reverse","func wrong"))
                db.execute("CREATE TRIGGER abort_edit BEFORE UPDATE ON documents BEGIN SELECT RAISE(ABORT,'failed'); END")
                with self.assertRaises(sqlite3.IntegrityError):
                    change(row['body']+' marker')
                self.assertEqual(db.execute("SELECT count(*) FROM history").fetchone()[0], history_size)
                self.assertTrue(db.execute("SELECT 1 FROM search WHERE search MATCH 'reverse' AND rowid=?", (row['rowid'],)).fetchone())
                db.execute("DROP TRIGGER abort_edit")
                db.execute("UPDATE documents SET summary='outofbandedit' WHERE rowid=?", (row['rowid'],))
                with self.assertRaisesRegex(ValueError, "unindexed edit"):
                    knowledge.check(db)
                knowledge.rebuild(db)
                knowledge.check(db)
                self.assertEqual(db.execute("SELECT rowid FROM search WHERE search MATCH 'outofbandedit'").fetchone()[0], row['rowid'])

    def test_release_connection_is_query_only(self) -> None:
        backend = SQLiteBackend(SKILL_ROOT)
        try:
            connection = backend.connection()
            self.assertEqual(connection.execute("PRAGMA query_only").fetchone()[0], 1)
            with self.assertRaises(sqlite3.OperationalError):
                connection.execute("DELETE FROM meta")
        finally:
            backend.close()

    def test_estimate_reads_character_metadata_without_decompression(self) -> None:
        catalog = search_docs.build_catalog(search_docs.load_records())
        root = search_docs.resolve_exact_selector(
            "language.collections", catalog, type("Args", (), {"domain": [], "kind": []})()
        )
        selected = search_docs.expand_records([root], catalog, "indexes", depth=1)
        backend = SQLiteBackend(SKILL_ROOT)
        pages = backend.load_pages(selected, include_content=False)
        backend.close()
        self.assertTrue(pages)
        self.assertTrue(all(page.content is None and page.characters > 0 for page in pages))

    def test_schema_mismatch_fails_closed(self) -> None:
        with tempfile.TemporaryDirectory(prefix="cangjie-db-schema-") as temporary:
            altered = Path(temporary) / "knowledge.sqlite3"
            shutil.copy2(DATABASE, altered)
            connection = sqlite3.connect(altered)
            connection.execute("UPDATE meta SET value='999' WHERE key='schema_version'")
            connection.commit()
            connection.close()
            backend = SQLiteBackend(SKILL_ROOT)
            backend.database = altered
            try:
                with self.assertRaisesRegex(ValueError, "unsupported knowledge database schema"):
                    backend.connection()
            finally:
                backend.close()

    def test_representative_expansions_are_complete_and_traceable(self) -> None:
        cases = [
            [
                "--node", "language.generic", "--view", "indexes",
                "--depth", "1", "--estimate", "--json",
            ],
            ["--node", "examples.project-build.unit-test", "--view", "leaves", "--json"],
        ]
        for arguments in cases:
            with self.subTest(arguments=arguments):
                completed = run_search(RELEASE_SEARCH, arguments)
                self.assertEqual(completed.returncode, 0, completed.stderr)
                payload = json.loads(completed.stdout)
                self.assertTrue(payload["roots"])
                self.assertTrue(payload["pages"])
                for page in payload["pages"]:
                    self.assertTrue(page["provenance"].startswith("https://"))
                    if "content" in page:
                        self.assertNotRegex(page["content"].splitlines()[0], r'\bsource="')

    def test_v5_query_contracts_cover_known_evaluation_failures(self) -> None:
        completed = run_search(
            RELEASE_SEARCH,
            [
                "--query", "PI std.math",
                "--query", "Array Float64 initialization constructor",
                "--query", "Byte literal byte b'a' b'0'",
                "--query", "Float64 isFinite isNaN isInf",
                "--query", "C FFI clang Werror native library",
                "--max-results", "3", "--json",
            ],
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        payload = json.loads(completed.stdout)
        results = {
            item["query"]: item["results"]
            for item in payload["queries"]
        }
        self.assertEqual(
            results["PI std.math"][0]["id"],
            "std.math.interface.floatingpoint.getpi",
        )
        self.assertEqual(
            results["Array Float64 initialization constructor"][0]["id"],
            "std.core.struct.array.init",
        )
        self.assertTrue(
            any("byte-literal-conversion" in item["id"] for item in results["Byte literal byte b'a' b'0'"])
        )
        self.assertTrue(
            any(item["id"] == "std.core.intrinsic.float64" for item in results["Float64 isFinite isNaN isInf"])
        )
        cffi_text = json.dumps(results["C FFI clang Werror native library"], ensure_ascii=False)
        self.assertIn("-Werror", cffi_text)

    def test_all_73_evaluation_queries_return_database_backed_results(self) -> None:
        queries = json.loads(EVALUATION_QUERIES.read_text(encoding="utf-8"))
        self.assertEqual(len(queries), 73)
        arguments: list[str] = []
        for query in queries:
            arguments.extend(("--query", query))
        arguments.extend(("--max-results", "3", "--json"))
        completed = run_search(RELEASE_SEARCH, arguments)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        payload = json.loads(completed.stdout)
        self.assertEqual([item["query"] for item in payload["queries"]], queries)
        for item in payload["queries"]:
            with self.subTest(query=item["query"]):
                self.assertTrue(item["results"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
