"""Apply reviewed SDK discrepancies to the initial import, including compact indexes."""

import json
import re
from pathlib import Path

from api106 import SIG, sha

FIXES = Path(__file__).resolve().parents[2] / "tests/api_calls/corrections.json"
QUARANTINE = (
    "std.unittest.class.testpackage.enableoptimizedmockforbench",
    "std.unittest.struct.keyoptimizemocksforbench",
    "std.unittest.struct.keyoptimizemocksforbench.prop-name",
    "std.unittest.struct.keyoptimizemocksforbench.prop-optimizemocksforbench",
    "stdx.unittest.data.class.serializableprovider.prop-isinfinite",
)


def short(sig):
    return re.sub(r"\b(?:public|func|prop) ", "", sig)


def move_unit_returns(db):
    """Rehome an extension grouped under the wrong receiver in the official index.

    Keep its historical ID and logical path usable. Only the parent relation,
    links, overload and source linkage change. This runs before errata so that
    correction ordinals refer to the final member inventories.
    """
    getter = "std.unittest.mock.class.getteractionselector"
    method = "std.unittest.mock.class.methodactionselector"
    extension = getter + ".extension.extend-methodactionselector-unit"
    source, target = getter + ".returns", method + ".returns"

    def read(doc):
        return db.execute("SELECT body, signatures FROM documents WHERE id=?", (doc,)).fetchone()

    original, overloads = read(source)
    destination, others = read(target)
    getter_body, index = read(getter)[0].split("## 扩展实现\n")
    method_body = read(method)[0]
    ext_body = read(extension)[0]
    before, unit = original.split("## func returns()\n")
    moved, kept = json.loads(overloads), json.loads(others)
    if len(moved) != 3 or len(kept) != 2 or not moved[-1].startswith("returns(): "):
        raise ValueError("review the selector receiver mapping before importing")
    kept.append(moved.pop())
    before = before.replace("汇总 3 个", "汇总 2 个")
    destination = destination.replace("汇总 2 个", "汇总 3 个")
    # The extension still lives under the historical getter path.
    link = "extensions/extend-methodactionselector-unit.md"
    new_link = "../getteractionselector/" + link
    index = index.replace(link, new_link)
    unit = unit.replace(link, new_link).replace(
        r"CardinalitySelector\<MethodActionSelector\<TRet>>",
        r"CardinalitySelector\<MethodActionSelector\<Unit>>",
    )
    ext_body = (
        ext_body.replace(f'parent="{getter}"', f'parent="{method}"')
        .replace(
            "[← GetterActionSelector<TRet>](../index.md)",
            "[← MethodActionSelector<TRet>](../../methodactionselector/index.md)",
        )
        .replace("(../returns.md)", "(../../methodactionselector/returns.md)")
        .replace(
            "returns(): CardinalitySelector<MethodActionSelector<TRet>>",
            "returns(): CardinalitySelector<MethodActionSelector<Unit>>",
        )
    )
    description = "仅当方法的返回类型为 `Unit` 时，才可用无参 `returns()` 指定空操作。"
    ext_body = ext_body.replace("扩展 MethodActionSelector 。", description)
    empty = "设置桩方法为空操作，返回 `Unit`。"
    ext_body = ext_body.replace("指定桩函数什么都不做。", empty)
    unit = unit.replace("指定桩函数什么都不做。", empty)
    destination = destination.replace(r"CardinalitySelector\<TRet> 对象实例", "调用次数选择器")
    index = index.replace("扩展 MethodActionSelector 。", description)
    db.execute(
        "UPDATE documents SET parent_id=?, body=?, summary=? WHERE id=?",
        (method, ext_body, description, extension),
    )
    db.executemany(
        "UPDATE documents SET body=? WHERE id=?",
        [
            (getter_body.rstrip() + "\n", getter),
            (method_body.rstrip() + "\n\n## 扩展实现\n" + index, method),
        ],
    )
    db.executemany(
        "UPDATE documents SET body=?,signatures=?,summary=? WHERE id=?",
        [
            (
                before.rstrip() + "\n",
                json.dumps(moved),
                "为属性读取指定返回值或生成返回值的闭包。",
                source,
            ),
            (
                destination.rstrip() + "\n\n## func returns()\n" + unit,
                json.dumps(kept),
                "为方法指定返回值或生成返回值的闭包。仅 `MethodActionSelector<Unit>` 支持无参 `returns()`。",
                target,
            ),
        ],
    )
    contract = db.execute(
        "UPDATE api_contracts SET doc_id=? WHERE doc_id=? AND ordinal=2", (target, source)
    )
    evidence = db.execute(
        "UPDATE evidence SET doc_id=? WHERE doc_id=? AND anchor='func-returns'", (target, source)
    )
    if contract.rowcount != 1 or evidence.rowcount != 1:
        raise ValueError("missing signature or evidence for MethodActionSelector<Unit>.returns()")


def correct_random_source(db, row, item, body):
    """Keep defaults on the concrete Random receiver only."""
    signatures = json.loads(row["signatures"])
    previous = short(item["old"])
    if item["ordinal"] != 0 or signatures != [previous, previous]:
        raise ValueError("unexpected RandomSource overload order")
    signatures[0] = short(item["new"])
    before, extension = body.split("适用扩展：[extend Random]")
    preamble, _ = before.split("### 契约")
    summary = (
        "通过 `RandomSource` 调用时必须传入 `mean` 和 `sigma`。以 `Random` 为接收者时可省略这两个参数。"
    )
    detail = (
        "### 契约\n\n均值 `mean` 和标准差 `sigma` 均为必填的具名参数。"
        "例如 `source.nextGaussianFloat64(mean: 0.0, sigma: 1.0)` 返回一个标准正态分布的样本。\n\n"
        "## Random 扩展\n\n适用扩展：[extend Random]"
    )
    db.execute(
        "UPDATE documents SET summary=?, body=?, signatures=? WHERE id=?",
        (summary, preamble + detail + extension, json.dumps(signatures), row["id"]),
    )
    db.execute(
        "UPDATE documents SET body=replace(body,?,?) WHERE id=?",
        ("`" + previous + "`", "`" + signatures[0] + "`", row["parent_id"]),
    )
    db.execute(
        "UPDATE api_contracts SET signature_hash=? WHERE doc_id=? AND ordinal=0",
        (sha(item["new"]), row["id"]),
    )


def apply(db):
    move_unit_returns(db)
    db.execute("ALTER TABLE documents ADD COLUMN availability TEXT NOT NULL DEFAULT 'documented'")
    fixes = json.loads(FIXES.read_text(encoding="utf-8"))
    for item in fixes:
        doc, i, old, new = (item[k] for k in ("doc_id", "ordinal", "old", "new"))
        row = db.execute("SELECT * FROM documents WHERE id=?", (doc,)).fetchone()
        if SIG.findall(row["body"])[i].strip() != old:
            raise ValueError(f"stale erratum: {doc}#{i}")
        brief, replacement = short(old), short(new)
        # Heading-only declarations retained the full text as a fallback.
        alternatives = [row["signature"], *json.loads(row["signatures"])]
        if old in alternatives and brief != old:
            db.execute(
                "UPDATE documents SET signatures=replace(signatures,?,?) WHERE id=?",
                (json.dumps(old), json.dumps(brief), doc),
            )
        elif brief not in alternatives:
            raise ValueError(f"no short form: {doc}#{i}")
        block = list(SIG.finditer(row["body"]))[i]
        body = (
            row["body"][: block.start(1)] + block[1].replace(old, new, 1) + row["body"][block.end(1) :]
        )
        body += "\n校勘：" + item["reason"] + "\n"
        if doc == "std.unittest.prop_test.interface.randomsource.nextgaussianfloat64":
            correct_random_source(db, row, item, body)
            continue
        title = row["title"]
        if new.startswith("static func ") and not old.startswith("static"):
            title = title.replace(".func ", ".static func ")
            body = body.replace("# " + row["title"] + "\n", "# " + title + "\n")
        db.execute("UPDATE documents SET body=?,title=? WHERE id=?", (body, title, doc))
        # Match whole compact declarations only, preserving unrelated overloads.
        scope = (
            doc.split(".arbitraryrange.")[0] + ".arbitraryrange"
            if ".arbitraryrange." in doc
            else row["parent_id"].split(".extension.")[0]
        )
        db.execute(
            """UPDATE documents SET body=replace(body,?,?),
                   signature=CASE WHEN signature=? THEN ? ELSE signature END,
                   signatures=replace(signatures,?,?) WHERE id=? OR substr(id,1,length(?))=?""",
            (
                "`" + brief + "`",
                "`" + replacement + "`",
                brief,
                replacement,
                json.dumps(brief),
                json.dumps(replacement),
                scope,
                scope + ".",
                scope + ".",
            ),
        )
        db.execute(
            "UPDATE api_contracts SET signature_hash=? WHERE doc_id=? AND ordinal=?", (sha(new), doc, i)
        )

        current = db.execute("SELECT signature,signatures FROM documents WHERE id=?", (doc,)).fetchone()
        if replacement not in [current[0], *json.loads(current[1])]:
            raise ValueError("compact signature not updated " + doc)

    db.execute("""UPDATE documents SET title=replace(title,'where where ','where '),
               signature=replace(signature,'where where ','where '),
               body=replace(body,'where where ','where ') WHERE id LIKE 'std.unittest.prop_test.%'""")
    for doc in QUARANTINE:
        row = db.execute("SELECT * FROM documents WHERE id=?", (doc,)).fetchone()
        note = "【暂不可用】官方文档收录，但 Linux x64 的仓颉 1.0.6 与 stdx 1.0.6.1 实测未能解析此声明。请勿据此生成调用。"
        body = row["body"].replace(
            "# " + row["title"] + "\n", "# " + row["title"] + "\n\n> " + note + "\n", 1
        )
        db.execute(
            "UPDATE documents SET availability='quarantined',body=?,summary=? WHERE id=?",
            (body, note, doc),
        )
        # Explicit parent browsing must not promote an unavailable member either.
        rel = (
            Path(row["path"])
            .relative_to(
                Path(
                    db.execute("SELECT path FROM documents WHERE id=?", (row["parent_id"],)).fetchone()[
                        0
                    ]
                ).parent
            )
            .as_posix()
        )
        db.execute(
            "UPDATE documents SET body=replace(body,?,?) WHERE id=?",
            ("](" + rel + ") | ", "](" + rel + ") | 【暂不可用】", row["parent_id"]),
        )
    db.execute("INSERT INTO meta VALUES('sdk_corrections',?)", (str(len(fixes)),))
