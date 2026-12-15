"""Loopback-only maintenance interface. The packaged Agent never imports this module."""
from __future__ import annotations

import argparse
import difflib
import hashlib
import json
import sqlite3
import subprocess
import sys
import threading
from contextlib import closing
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path, PurePosixPath
from urllib.parse import parse_qs, urlsplit

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))
import knowledge  # noqa: E402
from knowledge import DEFAULT_DB, connect, update_document  # noqa: E402

ASSETS = {
    "/": ("index.html", "text/html"),
    "/style.css": ("style.css", "text/css"),
    "/app.js": ("app.js", "text/javascript"),
    "/desk.js": ("desk.js", "text/javascript"),
    "/reader.js": ("reader.js", "text/javascript"),
    "/landscape.svg": ("landscape.svg", "image/svg+xml"),
}
# Shortcuts only determine the first few rows of the unfiltered catalogue.
PICKS = (
    "examples.collections.hashmap-counting",
    "std.collection.class.arraylist",
    "std.core.enum.option.map",
    "examples.concurrency.spawn-future",
    "language.collections.array",
    "examples.json.json-parse",
    "std.core.struct.string",
    "examples.abstractions.generic-constraint",
    "examples.project-build.cjpm-minimal",
    "std.collection.class.hashmap",
    "examples.network.http-request",
    "examples.functions.default-parameters",
)
CATEGORY = """CASE WHEN id LIKE 'examples.%' THEN 'examples'
                   WHEN domain IN ('all','api') THEN 'index' ELSE domain END"""
PAGE_SIZE = 30
MAX_PAYLOAD = 1024 * 1024
FIELDS = ("title", "summary", "body")
QUERY_SLOTS = threading.BoundedSemaphore(3)
DOMAINS = ("", "language", "std", "stdx", "tools", "examples")
REVIEW_FILTERS = {
    "quarantined": "availability = 'quarantined'",
    "without-evidence": "NOT EXISTS (SELECT 1 FROM evidence WHERE doc_id=documents.id)",
    "topic-only": """EXISTS (SELECT 1 FROM evidence WHERE doc_id=documents.id)
                      AND NOT EXISTS (SELECT 1 FROM evidence
                                      WHERE doc_id=documents.id AND relation!='topic')""",
    "corrected": "EXISTS (SELECT 1 FROM evidence WHERE doc_id=documents.id AND relation='erratum')",
}


def context(db, _params):
    """Namespace local drafts by database file without exposing the filesystem path."""
    path = db.execute("PRAGMA database_list").fetchone()["file"]
    meta = dict(db.execute("SELECT * FROM meta"))
    return {"version": meta["cangjie_version"], "stdx": meta["stdx_version"],
            "workspace": hashlib.sha256(path.encode()).hexdigest()}


def quality(db, _params):
    """Serve the reviewed reference, never local process logs or private searches."""
    from maintenance import gates

    try:
        paired = gates.read(gates.REFERENCES / "paired-challenge106.json")
        cases = gates.triage(gates.REFERENCES)["queries"]
        report = gates.read(gates.REFERENCES / "challenge106.json")
        published = report["sha256"]
        database = Path(db.execute("PRAGMA database_list").fetchone()["file"])
        db_key = DEFAULT_DB.relative_to(gates.ROOT).as_posix()
        matches = (gates.digest(database) == published[db_key]
                   and not Path(str(database) + "-wal").exists()
                   and all(gates.digest(gates.ROOT / key) == sha
                           for key, sha in published.items() if key.startswith("scripts/")
                           and not key.startswith("scripts/tests/")))
        totals = {key: 0 for key in ("positive", "negative", "hits_at_1", "hits_at_5", "correct_abstentions")}
        for name in gates.CORPORA:
            run = gates.read(gates.REFERENCES / f"{name}.json")
            for key in totals:
                totals[key] += run["variants"]["python_hybrid"]["overall"][key]
        catalog = {p: {"id": i, "title": t} for p, i, t in db.execute("SELECT path,id,title FROM documents")}
        return {
            "matches": matches, "overall": totals,
            "reserved": {mode: values["overall"] for mode, values in paired["variants"].items()},
            "cases": [{"query": c["query"], "domain": c.get("domain", ""), "rank": c["rank"],
                       "issue": c["issue"], "reference": f'{c["corpus"]} · {c["row"]}',
                       "targets": [catalog[p] for p in c["relevant"] if p in catalog]} for c in cases],
        }
    except (OSError, KeyError, ValueError) as error:
        raise RuntimeError("发布报告缺失或题集发生变化，请重新校验。") from error


def references(db, params):
    """Resolve references against the saved bodies in one read snapshot."""
    row = db.execute("SELECT path,revision FROM documents WHERE id=?", (params.get("id"),)).fetchone()
    if row is None:
        raise KeyError("条目不存在。")
    target = PurePosixPath(row["path"])
    outgoing, incoming, catalogue = [], [], {}
    for item in db.execute("SELECT id,path,title,kind,availability,body FROM documents ORDER BY id"):
        path = PurePosixPath(item["path"])
        info = {key: item[key] for key in ("id", "title", "kind", "availability")}
        catalogue[path] = info
        if path != target and target.name not in item["body"] and "%" not in item["body"]:
            continue
        links = knowledge.local_targets(path, item["body"])
        if path == target:
            outgoing = list(dict.fromkeys(links))
        if target in links:
            incoming.append(info)
    return {"incoming": incoming, "outgoing": [catalogue[p] for p in outgoing if p in catalogue],
            "unresolved": [str(p) for p in outgoing if p not in catalogue], "revision": row["revision"]}


def agent_search(database, payload):
    """Isolate the CLI's process-global backend. Never run code from an article."""
    if not isinstance(payload, dict) or set(payload) - {"query", "domain", "strategy"}:
        raise ValueError("试查参数无效。")
    query = payload.get("query")
    domain, strategy = payload.get("domain", ""), payload.get("strategy", "hybrid")
    if not isinstance(query, str) or not query.strip() or len(query) > 240 or "\0" in query:
        raise ValueError("请输入 1 至 240 个字符的查询。")
    if domain not in DOMAINS or strategy not in ("baseline", "rules", "hybrid"):
        raise ValueError("未知的检索范围或策略。")
    command = [sys.executable, "-I", "-B", str(HERE.parent / "scripts/search_docs.py"),
               "--json", "--explain", "--db", str(database), "--max-results", "5",
               "--strategy", strategy, "--query=" + query.strip()]
    if domain:
        command.extend(["--domain", domain])
    if not QUERY_SLOTS.acquire(blocking=False):
        raise ConnectionError("当前试查较多，请稍后再试。")
    try:
        result = subprocess.run(command, capture_output=True, timeout=8, encoding="utf-8",
                                stdin=subprocess.DEVNULL)
        if result.returncode:
            raise ValueError("试查失败，请缩短查询或检查本地检索器。")
        return json.loads(result.stdout)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise ConnectionError("检索器暂时不可用，请稍后再试。") from error
    finally:
        QUERY_SLOTS.release()


def catalogue(db, params):
    """Find literals, including punctuation and %/_. Never treat user text as SQL."""
    terms = params.get("q", "").lower().split()
    if len(terms) > 12 or len(params.get("q", "")) > 160:
        raise ValueError("请使用不超过 12 个关键词、160 个字符。")
    page = int(params.get("page", "1"))
    if not 1 <= page <= 1_000_000:
        raise ValueError("页码超出范围。")

    filters, values = [], []
    for name in ("domain", "kind", "parent_id"):
        if params.get(name):
            column = CATEGORY if name == "domain" else name
            filters.append(f"{column} = ?")
            values.append(params[name])
    if review := params.get("review"):
        if review not in REVIEW_FILTERS:
            raise ValueError("未知的校对筛选项。")
        filters.append(REVIEW_FILTERS[review])
    if params.get("modified") == "1":
        filters.append("revision > 1")
    if params.get("ids") is not None:
        ids = json.loads(params["ids"])
        if not isinstance(ids, list) or len(ids) > 100 or not all(isinstance(i, str) for i in ids):
            raise ValueError("条目列表无效。")
        filters.append(f"id IN ({','.join('?' for _ in ids)})")
        values.extend(ids)

    # Metadata outranks incidental matches in examples and index tables.
    columns = ("title", "id", "summary", "body")
    for term in terms:
        filters.append("(" + " OR ".join(f"instr(lower({c}), ?)" for c in columns) + ")")
        values.extend([term] * len(columns))
    where = (" WHERE " + " AND ".join(filters)) if filters else ""
    order = params.get("sort", "")
    if order == "title":
        ordering = "title COLLATE NOCASE"
    elif order == "recent" or (not order and params.get("modified") == "1"):
        ordering = "(SELECT max(changed_at) FROM history WHERE doc_id = documents.id) DESC"
    elif terms:
        ordering = "(lower(id) = ? OR lower(title) = ?) DESC, "
        values.extend([" ".join(terms)] * 2)
        scores = []
        for term in terms:
            scores.append(
                "CASE WHEN instr(lower(title), ?) THEN 8 WHEN instr(lower(id), ?) THEN 5"
                " WHEN instr(lower(summary), ?) THEN 2 ELSE 0 END"
            )
            values.extend([term] * 3)
        ordering += " + ".join(scores) + " DESC, length(title)"
    else:
        ordering = "CASE id " + " ".join(f"WHEN ? THEN {i}" for i, _ in enumerate(PICKS))
        ordering += f" ELSE {len(PICKS)} END"
        values.extend(PICKS)
    # One pass over matching rows, no second scan of the full text for the count.
    sql = f"""SELECT id, {CATEGORY} AS domain, title, summary, kind, revision, availability, count(*) OVER() AS total
              FROM documents {where}
              ORDER BY {ordering}, id LIMIT ? OFFSET ?"""
    rows = db.execute(sql, [*values, PAGE_SIZE, (page - 1) * PAGE_SIZE]).fetchall()
    if not rows and page > 1:
        return catalogue(db, dict(params, page="1"))
    items = [dict(r) for r in rows]
    total = 0
    for item in items:
        total = item.pop("total")
    return {"items": items, "total": total, "page": page, "size": PAGE_SIZE}


def details(db, params):
    key = "path" if "path" in params else "id"
    row = db.execute(
        f"""SELECT d.id, d.title, d.summary, d.body, d.path, d.kind, d.domain,
                   d.source, d.package, d.availability, d.index_hash, d.revision, d.parent_id, p.title AS parent_title,
                   (SELECT count(*) FROM documents c WHERE c.parent_id=d.id) AS children
            FROM documents d LEFT JOIN documents p ON d.parent_id = p.id
            WHERE d.{key} = ?""", (params.get(key),)
    ).fetchone()
    if not row:
        raise KeyError("条目不存在。")
    record = dict(row)
    record["evidence"] = [dict(r) for r in db.execute(
        """SELECT s.url, s.title, s.version, s.sha256, e.anchor, e.relation, e.excerpt_hash FROM evidence e
           JOIN sources s ON s.url = e.url WHERE doc_id = ? ORDER BY s.url, e.anchor""",
        (record["id"],)
    )]
    return record


def history(db, params):
    """A history row carries the reason/time when the prior revision was replaced."""
    doc = details(db, params)
    args = (doc["id"],)
    if "revision" not in params:
        rows = db.execute(
            """SELECT revision, changed_at, reason FROM history
               WHERE doc_id = ? ORDER BY revision DESC""", args
        )
        return {"current": doc["revision"], "items": [dict(r) for r in rows]}
    revision = int(params["revision"])
    if not 1 <= revision < doc["revision"]:
        raise KeyError("历史版本不存在。")
    row = db.execute(
        """SELECT revision, title, summary, body FROM history
           WHERE doc_id = ? AND revision = ?""", (*args, revision)
    ).fetchone()
    if not row:
        raise KeyError("历史版本不存在。")
    return dict(row)


def diff(before, after):
    """Calculate change groups with bounded context. No HTML returned to the client."""
    changes = {}
    for field in FIELDS:
        if before[field] == after[field]:
            continue
        left, right = before[field].split("\n"), after[field].split("\n")
        lines = difflib.unified_diff(left, right, n=2, lineterm="")
        changes[field] = list(lines)[2:]
    return changes


def write(db, payload, *, preview=False):
    if (not isinstance(payload, dict)
            or any(not isinstance(payload.get(k), str) for k in ("id", *FIELDS, "reason"))
            or type(payload.get("revision")) is not int):
        raise ValueError("缺少字段或字段类型无效。")
    if not all(payload[f].strip() for f in FIELDS):
        raise ValueError("请填写标题、摘要和正文。")
    if len(payload["reason"]) > 240 or (not preview and not payload["reason"].strip()):
        raise ValueError("修改说明应在 1 至 240 字之间。")
    if preview:
        db.execute("BEGIN")
    doc = db.execute("SELECT * FROM documents WHERE id=?", (payload["id"],)).fetchone()
    if doc is None:
        raise KeyError("条目不存在。")
    if (payload["revision"] != doc["revision"]
            or ("base" in payload and payload["base"] != doc["index_hash"])):
        raise RuntimeError("此条目已有变化。草稿仍保留，请复制后重新载入。")
    if any(len(payload[field]) > limit for field, limit in zip(FIELDS, (512, 4096, 250000))):
        raise ValueError("字段过长。")
    if preview:
        values = knowledge.prepare_edit(db, doc, reason=payload["reason"] or "预览",
                                        **{key: payload[key] for key in FIELDS})
        return diff(doc, dict(zip(FIELDS, values[:3], strict=True)))
    if all(payload[f] == doc[f] for f in FIELDS):
        raise ValueError("内容没有变化。")
    revision = update_document(
        db, doc["id"], revision=payload["revision"], reason=payload["reason"].strip(),
        **{key: payload[key] for key in FIELDS}
    )
    if revision == doc["revision"]:
        raise ValueError("正文首行标题会自动同步，请直接修改标题栏。")
    return {"revision": revision}


def stats(db, _params):
    rows = db.execute(f"""SELECT {CATEGORY} AS domain, kind, count(*) AS amount, sum(revision > 1) AS edited
                         FROM documents GROUP BY 1, 2 ORDER BY 1, 2""")
    return [dict(r) for r in rows]


GET_ROUTES = {"/api/context": context, "/api/quality": quality, "/api/references": references,
              "/api/stats": stats, "/api/list": catalogue,
              "/api/document": details, "/api/history": history}


class Handler(BaseHTTPRequestHandler):
    def send(self, status, data, mime="application/json"):
        if mime == "application/json":
            data = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; object-src 'none'; frame-ancestors 'none'; "
                         "base-uri 'none'; form-action 'none'")
        self.end_headers()
        self.wfile.write(data)

    def log_request(self, code="-", size="-"):
        # Don't copy search terms or document identifiers into access logs.
        if str(code).startswith("5"):
            self.log_error("HTTP %s", code)

    def do_GET(self):
        self.dispatch(False)

    def do_POST(self):
        self.dispatch(True)

    def dispatch(self, post):
        try:
            host = f"127.0.0.1:{self.server.server_port}"
            if self.headers.get_all("Host") != [host]:
                return self.send(403, {"error": "请使用启动时显示的本地地址。"})
            url = urlsplit(self.path)
            if not post and url.path in ASSETS:
                file, mime = ASSETS[url.path]
                return self.send(200, (HERE / file).read_bytes(), mime)
            if post:
                if (self.headers.get_all("Origin") != ["http://" + host]
                        or self.headers.get("X-Cangjie-Editor") != "1"
                        or self.headers.get_content_type() != "application/json"
                        or "Transfer-Encoding" in self.headers):
                    return self.send(403, {"error": "请从本地维护页面提交。"})
                if url.path not in {"/api/update", "/api/diff", "/api/search"}:
                    raise KeyError("unknown route")
                size = int(self.headers.get("Content-Length", "-1"))
                if not 0 < size <= MAX_PAYLOAD:
                    return self.send(413, {"error": "一次提交请控制在 1 MiB 以内。"})
                incoming = json.loads(self.rfile.read(size).decode("utf-8"))
                if url.path == "/api/search":
                    return self.send(200, agent_search(self.server.database, incoming))
                preview = url.path == "/api/diff"
                with closing(connect(self.server.database, writable=not preview)) as db:
                    data = write(db, incoming, preview=preview)
            else:
                route = GET_ROUTES[url.path]
                params = {k: v[0] for k, v in parse_qs(url.query, max_num_fields=15).items()}
                with closing(connect(self.server.database)) as db:
                    db.execute("BEGIN")
                    data = route(db, params)
            self.send(HTTPStatus.OK, data)
        except KeyError:
            self.send(404, {"error": "条目、版本或接口不存在。"})
        except (ValueError, RecursionError) as error:
            self.send(400, {"error": str(error)})
        except RuntimeError as error:
            self.send(409, {"error": str(error)})
        except sqlite3.Error as error:
            self.send(503, {"error": "数据库操作失败，请检查文件权限或稍后重试。"})
            self.log_error("SQLite: %s", error)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except ConnectionError as error:
            self.send(503, {"error": str(error)})


def make_server(database: Path, port=8765):
    if not database.is_file():
        raise FileNotFoundError(database)
    with closing(connect(database)) as db:
        stats(db, {})
        db.execute("SELECT revision, changed_at FROM history LIMIT 0")
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.database = database
    return server


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    with make_server(args.db.resolve(), args.port) as server:
        print(f"{server.database}\nhttp://127.0.0.1:{server.server_port}/", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
