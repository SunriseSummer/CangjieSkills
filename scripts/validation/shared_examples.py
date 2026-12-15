#!/usr/bin/env python3
"""Audit shared run examples and preview or apply one explicitly directed repair."""
from __future__ import annotations

import argparse
from collections import defaultdict
from contextlib import closing
from dataclasses import dataclass
from difflib import unified_diff
import json
from pathlib import Path
import re
import shlex
import sqlite3
import sys

import test_examples as examples
import knowledge

MANIFEST = examples.CONTRACTS / "shared.json"


@dataclass(frozen=True)
class Example:
    row: sqlite3.Row
    program: examples.Block
    expected: examples.Block | None

    @property
    def key(self):
        return self.program.test_id


def pairs(path: Path = MANIFEST) -> dict[str, str]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("schema") != 1 or not isinstance(data.get("pairs"), list) or not data["pairs"]:
        raise ValueError("共享示例清单格式错误或清单为空")
    mapping = {}
    used = set()
    for row in data["pairs"]:
        if set(row) != {"primary", "example"}:
            raise ValueError("每组示例须声明 primary 和 example")
        left, right = row["primary"], row["example"]
        for key in (left, right):
            if not isinstance(key, str) or not examples.ID_RE.fullmatch(key) or key in used:
                raise ValueError(f"无效或重复的共享示例 ID {key!r}")
            used.add(key)
        mapping[left] = right
    return mapping


def index(rows) -> dict[str, Example]:
    by_path = {Path(row["path"]): row for row in rows}
    blocks, issues = examples.extract(by_path.values())
    issues.extend(examples.validate(blocks))
    if issues:
        first = issues[0]
        raise ValueError(f"{first.path}:{first.line} {first.reason}")
    expected = {b.attrs["for"]: b for b in blocks if b.mode == "expect"}
    return {b.test_id: Example(by_path[b.path], b, expected.get(b.test_id))
            for b in blocks if b.mode == "run"}


def differences(left: Example, right: Example) -> list[str]:
    def settings(block, identity):
        return {name: value for name, value in block.attrs.items() if name != identity}

    errors = []
    if left.program.content != right.program.content:
        errors.append("源码")
    if settings(left.program, "id") != settings(right.program, "id"):
        errors.append("运行参数或能力声明")
    a, b = left.expected, right.expected
    if a is None or b is None:
        errors.append("缺少输出断言")
    else:
        if a.content != b.content:
            errors.append("预期输出")
        if a.language != b.language or settings(a, "for") != settings(b, "for"):
            errors.append("输出匹配规则")
    return errors


def validate_pair(left: Example, right: Example):
    if (left.program.path.parts[0] not in {"api", "language"}
            or right.program.path.parts[0] != "examples"):
        raise ValueError(f"{left.key} 和 {right.key} 的条目位置与清单不符")


def audit(items: dict[str, Example], mapping: dict[str, str]) -> list[str]:
    errors = []
    for key, other in mapping.items():
        missing = {key, other} - items.keys()
        if missing:
            errors.append(f"清单中的运行示例缺失 {sorted(missing)}")
            continue
        validate_pair(items[key], items[other])
        drift = differences(items[key], items[other])
        if drift:
            errors.append(f"{key} ↔ {other}　{'、'.join(drift)}")
    # Even a registered pair cannot silently acquire a third copy.
    groups = defaultdict(set)
    for key, item in items.items():
        groups[item.program.content.strip()].add(key)
    registered = {frozenset(pair) for pair in mapping.items()}
    for keys in groups.values():
        if len(keys) > 1 and frozenset(keys) not in registered:
            errors.append(f"未登记的重复源码 {sorted(keys)}")
    return errors


def render(block: examples.Block, key: str) -> str:
    """Render only the replacement fence, retaining the destination's test ID."""
    attrs = dict(block.attrs)
    attrs["id" if block.mode == "run" else "for"] = key
    info = " ".join(f"{name}={shlex.quote(value)}" for name, value in attrs.items())
    longest = max((len(t) for t in re.findall(r"`+", block.content)), default=0)
    marker = "`" * max(3, longest + 1)
    return f"{marker}{block.language} {info}\n{block.content}{marker}\n"


def synchronize(source: Example, target: Example) -> str:
    if not source.expected or not target.expected:
        raise ValueError("请先补齐缺失的输出断言，确保目标位置明确")
    lines = target.row["body"].splitlines(keepends=True)
    replacements = [(source.program, target.program), (source.expected, target.expected)]
    for original, current in sorted(replacements, key=lambda pair: pair[1].line, reverse=True):
        start = current.line - 1
        stop = start + current.content.count("\n") + 2
        fence = render(original, target.key)
        if not lines[stop - 1].endswith("\n"):
            fence = fence.rstrip("\n")
        lines[start:stop] = [fence]
    body = "".join(lines)
    updated = index([dict(target.row, body=body)])
    if target.key not in updated or differences(source, updated[target.key]):
        raise ValueError("同步后的内容无法通过复核")
    return body


def apply(db, source: Example, target: Example, body: str, reason: str):
    """Check both revisions in the editor's write transaction, without changing the schema."""
    # The editor guards the destination. A connection-local trigger verifies the
    # source immediately before writing, including changes made after preview.
    db.execute("""CREATE TEMP TRIGGER shared_source_guard BEFORE UPDATE ON main.documents
                  WHEN NOT EXISTS (SELECT 1 FROM documents
                                   WHERE id=shared_source() AND revision=shared_revision())
                  BEGIN SELECT RAISE(ABORT, '共享示例来源已改变，请重新预览'); END""")
    try:
        db.create_function("shared_source", 0, lambda: source.row["id"])
        db.create_function("shared_revision", 0, lambda: source.row["revision"])
        return knowledge.update_document(
            db, target.row["id"], revision=target.row["revision"], title=target.row["title"],
            summary=target.row["summary"], body=body,
            reason=f"同步 {source.key} 至 {target.key}，{reason}",
        )
    finally:
        db.execute("DROP TRIGGER temp.shared_source_guard")
        db.create_function("shared_source", 0, None)
        db.create_function("shared_revision", 0, None)


def run(db, args):
    mapping = pairs()
    items = index(db.execute("SELECT * FROM documents ORDER BY id"))
    if not args.from_id:
        errors = audit(items, mapping)
        print(f"运行示例 {len(items)} 项，共享 {len(mapping)} 对，问题 {len(errors)} 项")
        for error in errors:
            print(error, file=sys.stderr)
        return int(bool(errors))
    reverse = {v: k for k, v in mapping.items()}
    primary = reverse.get(args.from_id, args.from_id)
    if primary not in mapping or primary not in items or mapping[primary] not in items:
        raise ValueError("该 ID 未登记，或配对示例缺失")
    source, target = items[primary], items[mapping[primary]]
    validate_pair(source, target)
    if args.from_id != primary:
        source, target = target, source
    src_rev, dst_rev = source.row["revision"], target.row["revision"]
    print(f"{source.key} → {target.key}  --source-revision {src_rev} --target-revision {dst_rev}")
    if args.apply and (args.source_revision, args.target_revision) != (src_rev, dst_rev):
        raise RuntimeError("预览后条目已有新版本，请重新核对")
    if not differences(source, target):
        print("两处示例一致，无需修改")
        return 0
    duplicates = [k for k, item in items.items() if k not in (source.key, target.key)
                  and item.program.content.strip() == source.program.content.strip()]
    if duplicates:
        raise ValueError(f"来源与其他示例重复 {duplicates}")
    body = synchronize(source, target)
    print("\n".join(unified_diff(target.row["body"].splitlines(), body.splitlines(),
                                 fromfile=target.key, tofile=target.key, lineterm="")))
    if args.apply:
        revision = apply(db, source, target, body, args.reason.strip())
        print(f"已保存目标修订 {revision}，请复核测试指纹并运行两处示例")
    else:
        print("仅预览，数据库没有写入")
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=knowledge.DEFAULT_DB)
    parser.add_argument("--from-id", help="Use this exact cjtest ID as the source of truth")
    parser.add_argument("--apply", action="store_true", help="Save the previewed change to the paired entry")
    parser.add_argument("--source-revision", type=int)
    parser.add_argument("--target-revision", type=int)
    parser.add_argument("--reason")
    args = parser.parse_args()
    if args.apply and not (args.from_id and args.source_revision and args.target_revision and
                           args.reason and args.reason.strip()):
        parser.error("--apply requires --from-id, --source-revision, --target-revision and --reason")
    try:
        with closing(knowledge.connect(args.db, writable=args.apply)) as db:
            return run(db, args)
    except (ValueError, RuntimeError, OSError, sqlite3.Error) as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    sys.exit(main())
