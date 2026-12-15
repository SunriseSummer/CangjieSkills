"""Reproduce the initial edition only. Refuses to overwrite an edited database."""

import argparse
import concurrent.futures
import json
import os
import tempfile
import urllib.request
from pathlib import Path

import api106
import errata106
import guide106
import polish106
from migrate_v2 import migrate
import knowledge

LOCK = Path(__file__).with_name("sources106.json")
BASE_HASH = "5f3536b504e4f4b8de155f40816a317acda9daeab1c3465b364cff8c7b707546"


def inputs(root, download):
    def ensure(entry):
        url, expected = entry
        if url.startswith(api106.STD):
            file = root / "docs" / url.removeprefix(api106.STD)
        elif url.startswith(api106.STDX):
            file = root / "extension/docs" / url.removeprefix(api106.STDX)
        elif url == api106.PROCESS:
            file = root / "process.cj"
        else:
            raise ValueError("unexpected source " + url)
        if not file.resolve().is_relative_to(root.resolve()):
            raise ValueError("unsafe path")
        if file.exists():
            data = file.read_bytes()
        elif download:
            with urllib.request.urlopen(url, timeout=60) as response:
                data = response.read()
        else:
            raise FileNotFoundError(file)
        if api106.sha(data) != expected:
            raise ValueError("source snapshot changed, review before importing: " + url)
        if not file.exists():
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(data)

    lock = json.loads(LOCK.read_text(encoding="utf-8"))
    with concurrent.futures.ThreadPoolExecutor(5) as pool:
        list(pool.map(ensure, lock.items()))
    return lock


def corrections(db):
    for row in db.execute("SELECT id,body,summary FROM documents ORDER BY rowid").fetchall():
        doc, body, summary = row
        before = body, summary
        for a, b in [
            ("用 1.0.5 清单", "用 1.0.6 清单"),
            ('cjc-version = "1.0.5"', 'cjc-version = "1.0.6"'),
            ("# 仓颉 1.0.5 知识库", "# 仓颉 1.0.6 知识库"),
            ("1.0.5 的实际异常契约", "1.0.6 的实际异常契约"),
            ("1.0.5 实测缓冲区", "1.0.6 实测缓冲区"),
            ("1.0.5 实测在 buffer", "1.0.6 实测在 buffer"),
            ("仓颉 1.0.5 应显式启用", "建议显式启用"),
            ("仓颉 1.0.5 没有 `isFinite()`", "仓颉 1.0.6 没有 `isFinite()`"),
            ("仓颉 1.0.5 也允许由包围", "仓颉 1.0.6 也允许由包围"),
            (
                "target/release/bin/main.exe --default=5`（其他平台为 `main`）",
                "target/release/bin/main --default=5`（Windows 为 `main.exe`）",
            ),
            ("仓颉 1.0.5 的 `Float64`", "仓颉 1.0.6 的 `Float64`"),
            ("仓颉 1.0.5 的签名和编译器实测", "仓颉 1.0.6 的签名和编译器实测"),
            ("`shiftPoint(n)` 的 1.0.5 方向", "`shiftPoint(n)` 的 1.0.6 方向"),
            ("仓颉 1.0.5 也接受在包围", "仓颉 1.0.6 也接受在包围"),
            ("仓颉/stdx 1.0.5.1 中 `DeflateFormat`", "stdx 1.0.6.1 中 `DeflateFormat`"),
            ("仓颉 1.0.5 / stdx 1.0.5.1 仅支持零参构造", "仓颉 1.0.6 / stdx 1.0.6.1 仅支持零参构造"),
            ("；仓颉 1.0.5 的 `std.unittest` 没有 `assertEquals` 函数", ""),
            ("仓颉 1.0.5 没有把任意 `Int64` 安全窄化为 `UInt32` 并返回 Option 的专用 API。", ""),
            ("，仓颉 1.0.5 未启用时捕获组边界可能产生无效 UTF-8", "，避免捕获组边界切分 UTF-8 字符"),
        ]:
            body, summary = body.replace(a, b), summary.replace(a, b)
        if doc == "stdx.encoding.json":
            body = body.replace("1.0.5.1", "1.0.6.1")
        if doc.endswith("1-3-自定义注解"):
            body = body.replace("import std.reflect.TypeInfo", "import std.reflect.ClassTypeInfo")
        if (body, summary) != before:
            db.execute("UPDATE documents SET body=?,summary=? WHERE id=?", (body, summary, doc))


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("original", type=Path)
    ap.add_argument("sources", type=Path)
    ap.add_argument("output", type=Path)
    ap.add_argument("--download", action="store_true", help="retrieve missing original pages only")
    a = ap.parse_args()
    if a.output.exists() or api106.sha(a.original.read_bytes()) != BASE_HASH:
        ap.error("require a fresh destination and the pinned schema-2 release")
    expected = inputs(a.sources, a.download)
    with tempfile.TemporaryDirectory(dir=a.output.parent) as tmp:
        path = Path(tmp) / "import.sqlite3"
        migrate(a.original, path)
        db = knowledge.connect(path, writable=True)
        try:
            with db:
                api = api106.apply(db, a.sources / "docs", a.sources / "extension/docs")
                guides = guide106.apply(db, a.sources / "docs")
                corrections(db)
                errata106.apply(db)
                polish106.apply(db)
                if dict(db.execute("SELECT url,sha256 FROM sources")) != expected:
                    raise ValueError("unexpected source inventory")
                db.execute("UPDATE meta SET value='official' WHERE key='import_stage'")
                db.execute(
                    "INSERT INTO meta VALUES('source_coverage',?)",
                    (json.dumps(dict(api=api, guides=guides)),),
                )
                knowledge.rebuild(db)
                print(knowledge.check(db), api, guides)
            db.execute("VACUUM")
        finally:
            db.close()
        # A competing editor may have created the destination in the meantime.
        os.link(path, a.output)


if __name__ == "__main__":
    main()
