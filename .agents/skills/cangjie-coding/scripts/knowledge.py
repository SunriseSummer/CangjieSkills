"""Single SQLite store. Runtime connections are read-only by default."""

from __future__ import annotations

import hashlib
import json
import posixpath
import re
import sqlite3
from pathlib import Path, PurePosixPath
from urllib.parse import unquote
from edition import CANGJIE
from doc_search.tokenizer import index_values

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT if (ROOT / "SKILL.md").is_file() else ROOT / ".agents/skills/cangjie-coding"
DEFAULT_DB = SKILL / "references/knowledge.sqlite3"
APPLICATION_ID = 0x434A534B
VERSION = 3
COLUMNS = "id,title,summary,body,signature,signatures"
SCHEMA = f"""
PRAGMA application_id={APPLICATION_ID};
PRAGMA user_version={VERSION};
CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT NOT NULL) WITHOUT ROWID;
CREATE TABLE documents(
    rowid INTEGER PRIMARY KEY, id TEXT NOT NULL UNIQUE, parent_id TEXT NOT NULL,
    domain TEXT NOT NULL, declared_domain TEXT NOT NULL, kind TEXT NOT NULL,
    level INTEGER NOT NULL CHECK(level>0), title TEXT NOT NULL CHECK(length(trim(title))>0),
    summary TEXT NOT NULL CHECK(length(trim(summary))>0),
    path TEXT NOT NULL UNIQUE, package TEXT NOT NULL, signature TEXT NOT NULL,
    signatures TEXT NOT NULL CHECK(json_valid(signatures) AND json_type(signatures)='array'),
    body TEXT NOT NULL CHECK(length(trim(body))>0),
    source TEXT NOT NULL, revision INTEGER NOT NULL DEFAULT 1 CHECK(revision>0),
    index_hash TEXT NOT NULL DEFAULT ''
);
CREATE INDEX by_parent ON documents(parent_id);
CREATE INDEX by_domain ON documents(domain, kind);
CREATE TABLE history(
    doc_id TEXT NOT NULL REFERENCES documents(id), revision INTEGER NOT NULL,
    title TEXT NOT NULL, summary TEXT NOT NULL, body TEXT NOT NULL,
    reason TEXT NOT NULL, changed_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    PRIMARY KEY(doc_id,revision)
) WITHOUT ROWID;
CREATE VIRTUAL TABLE search USING fts5(
    symbols,title,summary,body,content='',tokenize="unicode61 tokenchars '_'"
);
CREATE TABLE sources(
    url TEXT PRIMARY KEY, sha256 TEXT NOT NULL, version TEXT NOT NULL, title TEXT NOT NULL
) WITHOUT ROWID;
CREATE TABLE evidence(
    doc_id TEXT NOT NULL REFERENCES documents(id),
    url TEXT NOT NULL REFERENCES sources(url), anchor TEXT NOT NULL, relation TEXT NOT NULL,
    excerpt_hash TEXT NOT NULL, PRIMARY KEY(doc_id,url,anchor,relation)
) WITHOUT ROWID;
CREATE INDEX by_source ON evidence(url);
"""


def connect(
    path: Path = DEFAULT_DB, writable: bool = False, *, expected_version: str | None = CANGJIE
) -> sqlite3.Connection:
    """Only offline review tools may opt into comparing other schema-compatible versions."""
    uri = Path(path).resolve().as_uri() + ("?mode=rw" if writable else "?mode=ro")
    db = sqlite3.connect(uri, uri=True, timeout=10)
    db.row_factory = sqlite3.Row
    try:
        db.execute("PRAGMA foreign_keys=ON")
        if not writable:
            db.execute("PRAGMA query_only=ON")
        if (
            db.execute("PRAGMA application_id").fetchone()[0] != APPLICATION_ID
            or db.execute("PRAGMA user_version").fetchone()[0] != VERSION
        ):
            raise ValueError("unsupported knowledge database schema")
        meta = dict(db.execute("SELECT * FROM meta"))
        if meta.get("schema_version") != str(VERSION):
            raise ValueError("unsupported knowledge database schema")
        version = meta.get("cangjie_version")
        if not version or (expected_version is not None and version != expected_version):
            raise ValueError(f"Expected a Cangjie {expected_version} knowledge database")
        return db
    except BaseException:
        db.close()
        raise


def _fingerprint(fields):
    return hashlib.sha256(json.dumps(fields, ensure_ascii=False).encode()).hexdigest()


def _index(db, rowid, fields):
    db.execute(
        "INSERT INTO search(rowid,symbols,title,summary,body) VALUES(?,?,?,?,?)",
        (rowid, *index_values(*fields)),
    )
    db.execute("UPDATE documents SET index_hash=? WHERE rowid=?", (_fingerprint(fields), rowid))


def rebuild(db):
    db.execute("INSERT INTO search(search) VALUES('delete-all')")
    for row in db.execute(f"SELECT rowid,{COLUMNS} FROM documents ORDER BY rowid"):
        _index(db, row[0], row[1:])
    db.execute("INSERT INTO search(search) VALUES('optimize')")
    db.execute("INSERT OR REPLACE INTO meta VALUES('document_count', (SELECT count(*) FROM documents))")


def check(db):
    """Check authoring invariants without mutating the canonical database."""
    if (
        db.execute("PRAGMA integrity_check").fetchone()[0] != "ok"
        or db.execute("PRAGMA foreign_key_check").fetchone()
    ):
        raise ValueError("SQLite integrity check failed")
    docs = dict(db.execute("SELECT id,parent_id FROM documents"))
    meta = dict(db.execute("SELECT * FROM meta"))
    if (
        len(docs) != int(meta["document_count"])
        or len(docs) != db.execute("SELECT count(*) FROM search").fetchone()[0]
    ):
        raise ValueError("stale index or document count")
    if docs.get("references") != "skill":
        raise ValueError("missing root")
    for doc in docs:
        node, visited = doc, set()
        while node != "references":
            if node in visited or node not in docs:
                raise ValueError(f"cycle or orphan at {doc}")
            visited.add(node)
            node = docs[node]
    for row in db.execute(f"SELECT {COLUMNS},index_hash FROM documents"):
        if _fingerprint(row[:-1]) != row[-1]:
            raise ValueError(f"unindexed edit at {row[0]}")
    if db.execute("SELECT rowid FROM documents EXCEPT SELECT rowid FROM search").fetchone():
        raise ValueError("FTS row mismatch")
    return len(docs)


_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
_TARGET = re.compile(r"(?<!\\)\]\(([^()\n]+)\)")
_CODE = re.compile(r"`[^`\n]*`")
_SIGNATURE = re.compile(r"^\s*(?:`{3,}|~{3,}).*?\brole\s*=\s*['\"]?signature\b")


def _blocks(text):
    """Yield prose lines and intact code fences, rejecting unfinished blocks."""
    marker = ""
    block = []
    for line in text.splitlines():
        match = _FENCE.match(line)
        if not marker:
            if not match:
                yield False, line
                continue
            marker = match[1]
            block = [line]
            continue
        block.append(line)
        if match and match[1].startswith(marker) and not match[2].strip():
            yield True, "\n".join(block)
            block = []
            marker = ""
    if marker:
        raise ValueError("代码围栏未闭合，请检查起止标记")


def local_targets(page: PurePosixPath, body: str) -> list[PurePosixPath]:
    """Resolve logical knowledge links without touching the filesystem."""
    result = []
    for fenced, line in _blocks(body):
        if fenced or "](" not in line:
            continue
        prose = _CODE.sub("", line)
        for match in _TARGET.finditer(prose):
            if not re.search(r"(?<!\\)\[", prose[: match.start()]):
                continue
            target = match[1].strip().strip("<>")
            if target.lower().startswith(("#", "https://", "http://", "mailto:")):
                continue
            name = unquote(target.split("#", 1)[0])
            result.append(PurePosixPath(posixpath.normpath(str(page.parent / name))))
    return result


def _signatures(body):
    return [
        block for fenced, block in _blocks(body) if fenced and _SIGNATURE.match(block.splitlines()[0])
    ]


def prepare_edit(db, row, *, title, summary, body, reason):
    """Use the same validation for previews, web saves and staged merges."""
    fields = title, summary, body, reason
    if not all(isinstance(x, str) and "\x00" not in x for x in fields):
        raise ValueError("字段必须为有效文本")
    title, summary, reason = title.strip(), summary.strip(), reason.strip()
    if not title or not summary or not body.strip() or len(title.splitlines()) != 1:
        raise ValueError("标题、摘要和正文不能为空，标题必须为单行")
    if not reason:
        raise ValueError("请填写修改原因")
    if any(len(v) > n for v, n in zip(fields, (512, 4096, 250000, 1024))):
        raise ValueError("字段过长")
    if summary.count("`") % 2 or "�" in title + summary + body:
        raise ValueError("检查摘要中的行内代码和正文中的乱码")
    if row["availability"] == "quarantined":
        raise ValueError("该条目已隔离，请先通过工具链复核可用状态")
    body = body.replace("\r\n", "\n").replace("\r", "\n")
    meta = row["body"].partition("\n")[0]
    if not body.startswith(meta + "\n# ") or body.count("<!-- cj-doc ") != 1:
        raise ValueError("请保留首行条目标识和第二行主标题")
    body = re.sub(r"\A(.*\n# )[^\n]*", lambda m: m[1] + title, body, count=1)
    if _signatures(row["body"]) != _signatures(body):
        raise ValueError("签名由官方资料校对，请通过资料导入流程修改签名")
    for target in set(local_targets(PurePosixPath(row["path"]), body)):
        if not db.execute("SELECT 1 FROM documents WHERE path=?", (str(target),)).fetchone():
            raise ValueError(f"知识链接不存在，请核对路径 {target}")
    return title, summary, body, reason


def _save_edit(db, row, *, title, summary, body, reason):
    """Caller owns the write transaction and has checked optimistic concurrency."""
    title, summary, body, reason = prepare_edit(
        db, row, title=title, summary=summary, body=body, reason=reason
    )
    if (title, summary, body) == (row["title"], row["summary"], row["body"]):
        return row["revision"]
    db.execute(
        """INSERT INTO history(doc_id,revision,title,summary,body,reason)
                  SELECT id,revision,title,summary,body,? FROM documents WHERE id=?""",
        (reason, row["id"]),
    )
    previous = index_values(*(row[k] for k in COLUMNS.split(",")))
    db.execute(
        """INSERT INTO search(search,rowid,symbols,title,summary,body)
                  VALUES('delete',?,?,?,?,?)""",
        (row["rowid"], *previous),
    )
    db.execute(
        "UPDATE documents SET title=?,summary=?,body=?,revision=revision+1 WHERE id=?",
        (title, summary, body, row["id"]),
    )
    _index(db, row["rowid"], (row["id"], title, summary, body, row["signature"], row["signatures"]))
    return row["revision"] + 1


def update_document(db, doc_id, *, revision, title, summary, body, reason):
    """Commit a revision snapshot and its FTS replacement together."""
    if type(revision) is not int or revision < 1:
        raise ValueError("无效修订号")
    with db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT * FROM documents WHERE id=?", (doc_id,)).fetchone()
        if row is None:
            raise KeyError(doc_id)
        if row["revision"] != revision:
            raise RuntimeError("此条目已有新版本，请先刷新并核对更改")
        return _save_edit(db, row, title=title, summary=summary, body=body, reason=reason)
