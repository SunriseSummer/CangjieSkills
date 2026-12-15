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


if __name__ == "__main__":
    unittest.main()
