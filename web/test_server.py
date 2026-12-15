"""Run from repository root with python -m unittest discover -s web."""
import json
import shutil
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from http.client import HTTPConnection
from pathlib import Path
from urllib.parse import urlencode

if __package__:
    from . import server
else:
    import server
from knowledge import check, connect


class WebTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = tempfile.TemporaryDirectory()
        cls.addClassCleanup(root.cleanup)
        cls.path = Path(root.name) / "试验 副本.sqlite3"
        shutil.copyfile(server.DEFAULT_DB, cls.path)
        cls.http = server.make_server(cls.path, port=0)
        cls.addClassCleanup(cls.http.server_close)
        cls.port = cls.http.server_port
        cls.base = f"http://127.0.0.1:{cls.port}"
        thread = threading.Thread(target=cls.http.serve_forever, daemon=True)
        thread.start()
        cls.addClassCleanup(cls.http.shutdown)

    def request(self, path, params=None, body=None, expected=200, extra=None):
        route = path + ("?" + urlencode(params) if params else "")
        headers = {}
        if body is not None:
            headers = {"Content-Type": "application/json", "X-Cangjie-Editor": "1",
                       "Origin": self.base}
        headers.update(extra or {})
        with closing(HTTPConnection("127.0.0.1", self.port, timeout=8)) as client:
            client.request("GET" if body is None else "POST", route,
                           json.dumps(body) if body is not None else None, headers)
            res = client.getresponse()
            content = res.read()
            self.assertIsNone(res.headers.get("Access-Control-Allow-Origin"))
            self.assertIn("frame-ancestors 'none'", res.headers["Content-Security-Policy"])
            if expected is not None:
                self.assertEqual(expected, res.status, content[:200])
            else:
                return res.status
            return json.loads(content) if res.headers.get_content_type() == "application/json" else content

    def test_reference_summary_and_live_copy(self):
        data = self.request("/api/quality")
        scores = data["overall"]
        self.assertEqual(scores["positive"] + scores["negative"], 1122)
        self.assertEqual(len(data["cases"]), scores["positive"] - scores["hits_at_1"]
                         + scores["negative"] - scores["correct_abstentions"])
        self.assertTrue(data["cases"][0]["targets"])
        self.assertNotIn(str(self.path.parent), json.dumps(data))
        self.assertIsInstance(data["matches"],bool)

    def test_static_and_local_origin(self):
        for path in server.ASSETS:
            self.assertTrue(self.request(path))
        self.request("/server.py", expected=404)
        self.request("/api/stats", expected=403, extra={"Host": "example.org"})
        for overrides in ({"Origin": "https://example.com"}, {"X-Cangjie-Editor": ""},
                          {"Content-Type": "text/plain"}):
            self.request("/api/update", body={}, extra=overrides, expected=403)
        self.request("/api/update", body=[], expected=400)
        self.request("/api/update", body={}, expected=413,
                     extra={"Content-Length": str(server.MAX_PAYLOAD + 1)})

    def test_catalogue_and_links(self):
        total = sum(row["amount"] for row in self.request("/api/stats"))
        listing = self.request("/api/list")
        self.assertEqual(total, listing["total"])
        first = {r["id"] for r in listing["items"]}
        second = {r["id"] for r in self.request("/api/list", {"page": 2})["items"]}
        self.assertTrue(second and first.isdisjoint(second))
        self.assertEqual(0, self.request("/api/list", {"q": "%_UNLIKELY_%_"})["total"])
        self.request("/api/list", {"page": "-1"}, expected=400)
        self.request("/api/list", {"q": "a " * 20}, expected=400)
        self.request("/api/document", {"id": "missing"}, expected=404)
        rows = self.request("/api/list", {"q": "ArrayList reverse", "domain": "std",
                                         "kind": "api-member"})["items"]
        self.assertTrue(all(row["domain"] == "std" and row["kind"] == "api-member" for row in rows))
        id_ = "std.collection.class.arraylist.reverse"
        self.assertIn(id_, {r["id"] for r in rows})
        member = self.request("/api/document", {"id": id_})
        self.assertEqual(id_, self.request("/api/document", {"path": member["path"]})["id"])
        self.assertTrue(member["source"] or member["evidence"])
        self.assertEqual(1, self.request("/api/list", {"ids": json.dumps([id_])})["total"])
        self.assertEqual(0, self.request("/api/list", {"ids": "[]"})["total"])
        parent = self.request("/api/list", {"parent_id": member["parent_id"]})
        self.assertIn(id_, {i["id"] for i in parent["items"]})

    def test_diff_edit_conflict_and_restore(self):
        query = {"id": "examples.collections.hashmap-counting"}
        doc = self.request("/api/document", query)
        rev = doc["revision"]
        marker = "UniqueWordForWebDraft"
        new = dict(doc, title=doc["title"] + " · 校对", summary=doc["summary"] + marker,
                   body=doc["body"] + "\n浏览器测试。", reason="说明变更")
        delta = self.request("/api/diff", body=new)
        self.assertEqual(set(server.FIELDS), set(delta))
        self.assertEqual(rev, self.request("/api/document", query)["revision"])
        self.request("/api/update", body=dict(new, title=""), expected=400)
        self.request("/api/update", body=dict(new, reason=""), expected=400)
        self.assertEqual(rev + 1, self.request("/api/update", body=new)["revision"])
        self.request("/api/update", body=new, expected=409)
        self.request("/api/diff", body=new, expected=409)
        self.assertEqual(1, self.request("/api/list", {"q": marker, "modified": "1"})["total"])
        snapshot = self.request("/api/history", dict(query, revision=rev))
        self.assertEqual(doc["body"], snapshot["body"])
        history = self.request("/api/history", query)
        self.assertEqual(rev + 1, history["current"])
        self.assertEqual("说明变更", history["items"][0]["reason"])
        restore = dict(snapshot, **query, revision=rev + 1, reason="还原")
        self.assertEqual(rev + 2, self.request("/api/update", body=restore)["revision"])
        self.assertEqual(doc["body"], self.request("/api/document", query)["body"])
        self.assertEqual(0, self.request("/api/list", {"q": marker})["total"])
        with closing(connect(self.path)) as db:
            self.assertGreater(check(db), 0)

    def test_concurrent_revision(self):
        doc = self.request("/api/document", {"id": "examples.concurrency.spawn-future"})
        def submit(n):
            return self.request("/api/update", body=dict(doc, summary=str(n), reason="并发测试"),
                                expected=None)
        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual([200, 409], sorted(pool.map(submit, (1, 2))))

    def test_signature_protection(self):
        query = {"id": "std.collection.class.arraylist.add"}
        doc = self.request("/api/document", query)
        self.assertIn("role=signature", doc["body"])
        self.request("/api/update", body=dict(doc, body=doc["body"].replace("role=signature", ""),
                                              reason="变更签名"), expected=400)
        self.assertEqual(doc, self.request("/api/document", query))


    def test_review_filters_and_provenance(self):
        context = self.request("/api/context")
        self.assertEqual("1.0.6", context["version"])
        self.assertRegex(context["workspace"], "^[a-f0-9]{64}$")
        self.request("/api/list", {"review": "unknown"}, expected=400)
        for selector in server.REVIEW_FILTERS:
            items = self.request("/api/list", {"review": selector})["items"]
            self.assertTrue(items, selector)
            doc = self.request("/api/document", {"id": items[0]["id"]})
            relations = {e["relation"] for e in doc["evidence"]}
            if selector == "quarantined":
                self.assertEqual("quarantined", doc["availability"])
                for route in ("update", "diff"):
                    self.request("/api/" + route, body=dict(doc, reason="保护", summary="修改"), expected=400)
            elif selector == "topic-only":
                self.assertEqual({"topic"}, relations)
            elif selector == "without-evidence":
                self.assertFalse(relations)
            else:
                self.assertIn("erratum", relations)
            for ref in doc["evidence"]:
                self.assertRegex(ref["excerpt_hash"], "^[0-9a-f]{64}$")

    def test_references_are_bidirectional_and_refresh_after_save(self):
        source, target = "examples.collections.hashmap-counting", "std.collection.class.arraylist.add"
        doc = self.request("/api/document", {"id": source})
        dest = self.request("/api/document", {"id": target})
        self.request("/api/references", {"id": "missing"}, expected=404)

        def links(key, direction):
            result = self.request("/api/references", {"id": key})
            self.assertFalse(result["unresolved"])
            ids = [row["id"] for row in result[direction]]
            self.assertEqual(len(ids), len(set(ids)))
            return ids

        self.assertIn(dest["parent_id"], links(target, "incoming"))
        relative = "../../" + dest["path"]
        previous = links(target, "incoming")
        literal = "\n\n示例内的链接不参与导航。\n```text\n[说明](invalid.md)\n```\n"
        new = dict(doc, body=doc["body"] + literal + f"\n[参考]({relative}) [重载]({relative}#one)\n", reason="补充引用")
        rev = self.request("/api/update", body=new)["revision"]
        try:
            self.assertIn(source, links(target, "incoming"))
            self.assertIn(target, links(source, "outgoing"))
        finally:
            self.request("/api/update", body=dict(doc, revision=rev, reason="恢复原文"))
        self.assertEqual(previous, links(target, "incoming"))

    def test_preview_checks_links_and_includes_automatic_title_change(self):
        query = {"id": "std.collection.class.arraylist.reverse"}
        doc = self.request("/api/document", query)
        change = dict(doc, title=doc["title"] + "（校对）", reason="标题")
        for route in ("update", "diff"):
            self.request("/api/" + route, body=dict(change, base="stale"), expected=409)
            for body in (doc["body"] + "\n[说明](missing.md)", doc["body"] + "\n~~~text",
                         doc["body"].replace("<!-- cj-doc", "<!-- modified")):
                self.request("/api/" + route, body=dict(change, body=body), expected=400)
        delta = self.request("/api/diff", body=change)
        self.assertIn("+# " + change["title"], delta["body"])
        self.assertEqual(doc, self.request("/api/document", query))

    def test_agent_trial_uses_selected_database_and_cannot_set_cli_flags(self):
        for payload in ([], {"query": " "}, {"query": "a" * 241},
                        {"query": "A", "domain": "unknown"}, {"query": "A", "strategy": "x"},
                        {"query": "A", "db": "another.db"}):
            self.request("/api/search", body=payload, expected=400)
        self.request("/api/search", body={"query": "a"}, expected=403, extra={"Origin": "null"})
        self.request("/api/search", expected=404)
        marker = self.path.parent / "unwanted-trace"
        self.request("/api/search", body={"query": "--trace-file=" + str(marker)})
        self.assertFalse(marker.exists())
        key = "std.collection.class.arraylist.add"
        doc = self.request("/api/document", {"id": key})
        changed = dict(doc, summary=doc["summary"] + " 核对标记", reason="试查")
        rev = self.request("/api/update", body=changed)["revision"]
        try:
            for strategy in ("hybrid", "rules", "baseline"):
                results = self.request("/api/search", body={"query": "ArrayList.add", "domain": "std",
                                                           "strategy": strategy})
                self.assertLessEqual(len(results), 5)
                self.assertEqual(changed["summary"], next(r["summary"] for r in results if r["id"] == key))
                self.assertTrue(all(r["domain"] == "std" for r in results))
                self.assertTrue(results[0]["evidence"])
        finally:
            self.request("/api/update", body=dict(doc, revision=rev, reason="恢复原文"))

if __name__ == "__main__":
    unittest.main()
