#!/usr/bin/env python3
"""Validate the progressive-disclosure structure, links and API traceability."""

from __future__ import annotations

import argparse
from contextlib import closing
import html
import json
import posixpath
import sqlite3
import re
import shlex
import sys
from collections import Counter, defaultdict
from pathlib import Path, PurePosixPath
from urllib.parse import unquote

sys.path.insert(0, str(Path(__file__).resolve().parent))
from markdown_rules import escape_inline_code_pipes_in_tables


if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")


DEV_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(DEV_ROOT / "scripts"))
import knowledge
import test_examples
import check_fragments

META_RE = re.compile(r"^<!--\s+cj-doc\s+(.+?)\s+-->$")
FENCE_RE = re.compile(r"^```([^`]*)$", re.MULTILINE)
LINK_TARGET_RE = re.compile(r"(?<!\\)\[(?:`[^`\n]*`|[^\]\n])*?(?<!\\)\]\(([^)\n]+)\)")
NON_LEAF_KINDS = {"index", "api-package", "api-type", "api-member-index", "guide-index", "guide-topic", "example-category"}
LOW_INFORMATION_SUMMARY_RE = re.compile(
    r"^(?:进入子页查看|说明.+的语法与约束|涵盖.+|列出相关 API 签名与用途|给出.+|.+（(?:命令或配置说明|规则正文|用法正文|示例正文)）)[。.]?$"
)
REDUNDANT_API_DECL_RE = re.compile(
    r"\[`(?:public\s+)?(?:class|interface|struct|enum)\s+|\[`public\s+(?:func|prop|let|var|const)\s+"
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Validate the layered Cangjie knowledge tree.")
    parser.add_argument("--db", type=Path, default=knowledge.DEFAULT_DB)
    parser.add_argument("--json", type=Path, help="Write validation report")
    return parser.parse_args()


def parse_meta(text: str) -> dict[str, str]:
    first = text.splitlines()[0] if text else ""
    match = META_RE.match(first)
    if not match:
        raise ValueError("first line must be a cj-doc metadata comment")
    attrs: dict[str, str] = {}
    for item in shlex.split(html.unescape(match.group(1))):
        if "=" not in item:
            raise ValueError(f"invalid metadata attribute: {item!r}")
        key, value = item.split("=", 1)
        if key in attrs:
            raise ValueError(f"duplicate metadata attribute: {key}")
        attrs[key] = value
    return attrs


def local_targets(page: PurePosixPath, text: str) -> list[PurePosixPath]:
    targets: list[PurePosixPath] = []
    visible: list[str] = []
    in_fence = False
    for line in text.splitlines():
        if re.match(r"^\s*```", line):
            in_fence = not in_fence
            continue
        if not in_fence:
            visible.append(re.sub(r"`[^`]*`", "", line))
    for match in LINK_TARGET_RE.finditer("\n".join(visible)):
        target = match.group(1).strip().strip("<>")
        if not target or target.startswith(("#", "http://", "https://", "mailto:")):
            continue
        file_part = unquote(target.split("#", 1)[0])
        targets.append(PurePosixPath(posixpath.normpath(str(page.parent / file_part))))
    return targets


def visible_lines(text: str) -> list[str]:
    """Return prose lines, excluding fenced code while preserving inline code."""
    result: list[str] = []
    fence: str | None = None
    for line in text.splitlines():
        match = re.match(r"^\s*(```+|~~~+)", line)
        if match:
            marker = match.group(1)[0]
            fence = marker if fence is None else (None if fence == marker else fence)
            continue
        if fence is None:
            result.append(line)
    return result


def unclosed_fence_marker(text: str) -> str | None:
    """Return the opening fence marker when a Markdown fence is not closed."""
    fence: str | None = None
    for line in text.splitlines():
        match = re.match(r"^\s*(`{3,}|~{3,})", line)
        if not match:
            continue
        marker = match.group(1)
        if fence is None:
            fence = marker
        elif marker[0] == fence[0] and len(marker) >= len(fence):
            fence = None
    return fence


def has_explanatory_language_prose(text: str) -> bool:
    """Distinguish explanations from headings, navigation and provenance boilerplate."""
    ignored_prefixes = (
        "<!--", "#", "|", "---", "← ", "→ ", "证据源：", "验证证据：",
        "粒度：", "文档 ID：", "源章节：",
    )
    for line in visible_lines(text):
        stripped = line.strip()
        if not stripped or stripped.startswith(ignored_prefixes):
            continue
        if re.fullmatch(r"\[[^]]+\]\([^)]*\)", stripped):
            continue
        return True
    return False


def main() -> int:
    args = parse_args()
    errors: list[str] = []
    warnings: list[str] = []
    try:
        with closing(knowledge.connect(args.db)) as db:
            db.execute("BEGIN")
            knowledge.check(db)
            records = [dict(row) for row in db.execute(
                "SELECT *, parent_id AS parent FROM documents ORDER BY id")]
            sources = db.execute("SELECT count(*) FROM sources").fetchone()[0]
            evidence = dict(db.execute("SELECT doc_id,count(*) FROM evidence GROUP BY doc_id"))
    except (ValueError, KeyError, sqlite3.Error) as exc:
        print(f"ERROR invalid SQLite knowledge store: {exc}")
        return 1
    by_id = {record["id"]: record for record in records}
    by_path = {PurePosixPath(record["path"]): record for record in records}
    if len(by_path) != len(records):
        errors.append("duplicate logical path")
    children = defaultdict(list)
    for record in records:
        children[record["parent"]].append(record)
        path = PurePosixPath(record["path"])
        if path.is_absolute() or ".." in path.parts or str(path) != record["path"]:
            errors.append(f"invalid logical path: {path}")
        if not record["source"].strip():
            errors.append(f"no provenance: {record['id']}")

    example_root = by_id.get("examples")
    if not example_root:
        errors.append("application example root is missing")
    else:
        example_children = children["examples"]
        for category in example_children:
            if category.get("kind") != "example-category":
                errors.append(f"examples root has non-category child: {category['id']}")
            leaves = children[category["id"]]
            if not leaves:
                errors.append(f"empty application example category: {category['id']}")
            for leaf in leaves:
                if leaf.get("kind") != "example-leaf":
                    errors.append(f"application category has non-leaf child: {leaf['id']}")
                leaf_text = leaf["body"]
                if leaf_text:
                    if not re.search(r"\bcjtest=(?:run|project)\b", leaf_text):
                        errors.append(f"application example is not runnable: {leaf['id']}")
                    lines = leaf_text.splitlines()
                    in_fence = False
                    for index, line in enumerate(lines):
                        if not line.strip().startswith("```"):
                            continue
                        if not in_fence:
                            previous = next(
                                (item.strip() for item in reversed(lines[:index]) if item.strip()),
                                "",
                            )
                            if not previous or previous.startswith(
                                ("```", "#", "<!--", "|", "- ", "* ", "+ ")
                            ):
                                errors.append(
                                    f"application example code block lacks context: "
                                    f"{leaf['id']}:{index + 1}"
                                )
                        in_fence = not in_fence

    max_lines: list[tuple[int, str]] = []
    linked_children: Counter[str] = Counter()
    parent_ids = {str(record.get("parent", "")) for record in records}
    link_count = 0
    for record in records:
        page = PurePosixPath(record["path"])
        text = record["body"]
        line_count = len(text.splitlines())
        max_lines.append((line_count, record["path"]))
        if text.startswith("<!-- cj-doc"):
            try:
                meta = parse_meta(text)
                for key in ("id", "kind", "parent", "level"):
                    if meta.get(key) != str(record.get(key, "")):
                        errors.append(f"{page}: stale embedded metadata {key}={meta.get(key)!r}")
            except ValueError as exc:
                errors.append(f"{page}: {exc}")

        parent_id = record.get("parent")
        if parent_id != "skill":
            parent = by_id.get(parent_id)
            if not parent:
                errors.append(f"{record['path']}: unknown parent {parent_id}")
            elif int(record.get("level", 0)) != int(parent.get("level", 0)) + 1:
                errors.append(
                    f"{record['path']}: level {record.get('level')} must equal parent "
                    f"{parent_id} level {parent.get('level')} + 1"
                )

        if "\ufffd" in text:
            errors.append(f"{record['path']}: contains Unicode replacement character")
        if any(line.lstrip().startswith("证据源：") for line in text.splitlines()):
            errors.append(f"{record['path']}: visible provenance footer is not part of the reading path")
        if marker := unclosed_fence_marker(text):
            errors.append(f"{record['path']}: unclosed Markdown fence {marker!r}")
        summary = str(record.get("summary", "")).strip()
        if summary.count("`") % 2:
            errors.append(f"{record['path']}: summary contains unclosed inline code: {summary}")
        if summary.endswith("…"):
            errors.append(f"{record['path']}: manifest summary is truncated")
        if LOW_INFORMATION_SUMMARY_RE.fullmatch(summary):
            errors.append(f"{record['path']}: low-information summary: {summary}")
        if re.fullmatch(r"`[^`]+`\s*演示(?:集合操作|字符串处理)。", summary):
            errors.append(f"{record['path']}: summary names an example without explaining the operations")
        if str(record.get("id", "")).startswith("language."):
            if summary.startswith("示例入口"):
                errors.append(f"{record['path']}: summary describes a code token instead of the feature")
            if summary in {"—", "-", "--"} or summary.endswith(("：", ":")):
                errors.append(f"{record['path']}: incomplete language summary: {summary!r}")
            if len(summary) < 12:
                errors.append(f"{record['path']}: language summary is too terse: {summary!r}")
            if record.get("kind") == "guide-leaf" and "```cangjie" in text and not has_explanatory_language_prose(text):
                errors.append(f"{record['path']}: code example lacks an explanatory introduction")
        prose_lines = visible_lines(text)
        for number, line in enumerate(text.splitlines(), 1):
            if line.lstrip().startswith("|") and escape_inline_code_pipes_in_tables(line) != line:
                errors.append(
                    f"{record['path']}:{number}: table contains an unescaped pipe inside inline code"
                )
        if any("_source/" in line.replace("\\", "/") for line in prose_lines):
            errors.append(f"{record['path']}: removed _source path remains in active content")
        if record["kind"] in {"api-package", "api-type", "api-member-index"}:
            for line in prose_lines:
                if line.startswith("|") and REDUNDANT_API_DECL_RE.search(line):
                    errors.append(f"{record['path']}: API overview repeats public/type declaration keywords")
                if line.startswith("|") and len(line) > 500:
                    errors.append(f"{record['path']}: API overview row exceeds 500 characters")
        if record["kind"] == "api-package":
            package_id = str(record["id"])
            if not re.fullmatch(r"(?:std|stdx)(?:\.[A-Za-z_][A-Za-z0-9_]*)+", package_id):
                errors.append(f"{record['path']}: invalid importable package id: {package_id}")
            if f"包路径：`{package_id}`" not in text:
                errors.append(f"{record['path']}: missing exact package path hint")
        if record["kind"].startswith("api-") and ("operator-item" in record["path"] or record["id"].endswith(".item")):
            errors.append(f"{record['path']}: lossy API slug uses item/operator-item")
        if record["kind"].startswith("api-"):
            if "legacy-api-" in text:
                errors.append(f"{record['path']}: inherited API example leaked into the active tree")
            for fence in FENCE_RE.finditer(text):
                info = fence.group(1).strip()
                if info.startswith("cangjie") and "cjtest=" not in info and "role=signature" not in info:
                    errors.append(f"{record['path']}: unclassified API Cangjie fence")
                    break
        if record["kind"] == "api-member" and "role=signature" not in text:
            errors.append(f"{record['path']}: API member leaf lacks an exact signature")
        normalized_path = record["path"].replace("\\", "/")
        if any(f"/{folder}/" in normalized_path for folder in ("classes", "interfaces", "structs", "enums")):
            parent_record = by_id.get(str(record.get("parent", "")))
            if record["kind"] == "api-member" and parent_record and parent_record.get("kind") == "api-package":
                errors.append(f"{record['path']}: nominal type page is classified as api-member")
        if "/macros/" in normalized_path and record["kind"] == "api-type":
            errors.append(f"{record['path']}: macro page is classified as api-type")

        targets = local_targets(page, text)
        link_count += len(targets)
        page_children: set[str] = set()
        for target in targets:
            if target not in by_path:
                errors.append(f"{record['path']}: broken link -> {target}")
            child = by_path.get(target)
            if child and child.get("parent") == record["id"]:
                page_children.add(child["id"])
        for child_id in page_children:
            linked_children[child_id] += 1

        is_non_leaf = record["kind"] in NON_LEAF_KINDS or record["id"] in parent_ids
        if is_non_leaf:
            for fence in FENCE_RE.finditer(text):
                if fence.group(1).strip().split(None, 1)[0:1] == ["cangjie"]:
                    errors.append(f"{record['path']}: non-leaf page contains a Cangjie fence")
                    break
        if is_non_leaf and line_count > 500:
            errors.append(f"{record['path']}: overview/index exceeds 500 lines ({line_count})")
        elif not is_non_leaf and line_count > 500:
            warnings.append(f"{record['path']}: leaf exceeds 500 lines ({line_count})")

    for record in records:
        if record.get("parent") == "skill":
            continue
        if linked_children[record["id"]] != 1:
            errors.append(f"{record['path']}: parent links to this child {linked_children[record['id']]} time(s), expected 1")

    for key, required in (
        ("language/macro/3-宏实现/3-2-属性宏.md", "@Foo[attrContent](inputContent)"),
        ("language/macro/6-典型示例代码/6-1-快速幂-编译时代码生成.md", "@power[10](n)"),
    ):
        doc = by_path.get(PurePosixPath(key))
        if doc and required not in doc["body"]:
            errors.append(f"{key}: macro syntax changed")

    for record in records:
        body = record["body"]
        for stale in ("std.runtime.GC(", "Console.stdout", "DateTime 的 func toString(DateTimeFormat)",
                      'cjc-version = "1.0.5"', "Cangjie Compiler: 1.0.5"):
            if stale in body:
                errors.append(f"{record['id']}: stale reference: {stale}")
        if record["kind"] == "api-member":
            if not record["signature"] and not json.loads(record["signatures"]):
                errors.append(f"{record['id']}: missing structured signature")
    for key in ("std.console", "std.objectpool", "std.posix"):
        if key in by_id:
            errors.append(f"deprecated-only package remains active: {key}")
    concurrent = by_id.get("std.collection.concurrent.class.concurrenthashmap")
    if concurrent and any(removed in concurrent["body"] for removed in ("put(key: K", "putIfAbsent(key: K")):
        errors.append("removed ConcurrentHashMap API remains")

    # A linked example is evidence of an available test, not a claim it passed.
    blocks, issues = test_examples.extract(records)
    links = {}
    try:
        probes, links = test_examples.probes(test_examples.CONTRACTS, by_id)
        blocks.extend(probes)
    except ValueError as exc:
        errors.append(str(exc))
    issues.extend(test_examples.validate(blocks))
    errors.extend(f"{issue.path}:{issue.line}: {issue.reason}" for issue in issues)
    classified = defaultdict(set)
    modes = Counter()
    try:
        fragments = set(json.loads(check_fragments.MANIFEST.read_text(encoding="utf-8")))
    except (ValueError, OSError) as exc:
        errors.append(f"invalid fragment manifest: {exc}")
        fragments = set()
    for block in blocks:
        mode = block.mode
        if (mode == "skip" and block.test_id == test_examples.BUILD_SCRIPT_ID
                and block.attrs.get("reason") == "verified-by-build-script-project-fixture"):
            mode = "project"
        if mode not in test_examples.RUNNABLE_MODES:
            continue
        modes[mode] += 1
        docs = links.get(block.test_id) or (by_path[PurePosixPath(block.path.as_posix())]["id"],)
        for key in docs:
            classified[key].add(mode)
            if block.test_id in fragments:
                classified[key].add("fragment")
    if fragments - {b.test_id for b in blocks if b.mode == "syntax"}:
        errors.append("fragment manifest references unknown or non-syntax examples")
    leaves = [r["id"] for r in records if r["id"] not in children]
    coverage = {
        "packages": sum(r["kind"] == "api-package" for r in records),
        "members": sum(r["kind"] == "api-member" for r in records),
        "signature_fences": sum(r["body"].count("role=signature") for r in records),
        "sources": sources,
        "documents_with_evidence": len(evidence),
        "leaf_count": len(leaves),
        "leaf_with_test": sum(bool(classified[key]) for key in leaves),
        "leaf_with_sdk_test": sum(bool(classified[key] - {"syntax"}) for key in leaves),
        "tests_by_mode": dict(modes),
        "syntax_with_compiler_fixture": len(fragments),
    }
    kinds = Counter(record["kind"] for record in records)
    max_lines.sort(reverse=True)
    report = {
        "records": len(records),
        "kinds": dict(sorted(kinds.items())),
        "coverage": coverage,
        "leaves_without_tests": [key for key in leaves if not classified[key]],
        "leaves_with_only_syntax": [key for key in leaves if classified[key] == {"syntax"}],
        "largest_pages": [{"lines": lines, "path": path} for lines, path in max_lines[:20]],
        "warnings": warnings,
        "errors": errors,
    }
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8", newline="\n")
    print(f"structure: records={len(records)} links_checked={link_count} warnings={len(warnings)} errors={len(errors)}")
    print("coverage: " + json.dumps(coverage, ensure_ascii=False))
    if warnings:
        for warning in warnings[:10]:
            print(f"WARNING {warning}")
    if errors:
        for error in errors[:50]:
            print(f"ERROR {error}")
        if len(errors) > 50:
            print(f"... {len(errors) - 50} more errors")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
