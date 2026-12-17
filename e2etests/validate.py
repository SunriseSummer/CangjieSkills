#!/usr/bin/env python3
"""Validate the portable end-to-end task corpus."""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

FORBIDDEN_DIRECTORIES = {
    "oracle",
    "target",
    "reports",
    "trace",
    "__pycache__",
    ".pytest_cache",
}
FORBIDDEN_SUFFIXES = {
    ".ps1",
    ".bat",
    ".cmd",
    ".dll",
    ".dylib",
    ".so",
    ".a",
    ".cjo",
    ".log",
    ".tmp",
}
sys.dont_write_bytecode = True
from measure import fingerprint
from accept_cli import TESTS as CLI_TESTS
from accept_case import ANSI

EXPECTED_TASKS = 61
EXPECTED_BOUNDED = 9


def load_manifest(path: Path) -> list[tuple[str, str]]:
    manifest = json.loads(path.read_text(encoding="utf-8-sig"))
    entries: list[tuple[str, str]] = []
    files = manifest.get("files", {})
    if isinstance(files, dict):
        for relative, metadata in files.items():
            digest = metadata if isinstance(metadata, str) else metadata["sha256"]
            entries.append((relative, digest))
    for metadata in manifest.get("frozen", []):
        entries.append((metadata["path"], metadata["sha256"]))
    return entries


def check_manifest(path: Path, errors: list[str]) -> None:
    root = path.parent.resolve()
    try:
        entries = load_manifest(path)
    except (OSError, KeyError, TypeError, json.JSONDecodeError) as exc:
        errors.append(f"invalid manifest {path}: {exc}")
        return
    for relative, expected in entries:
        candidate = (root / relative).resolve()
        if not candidate.is_relative_to(root):
            errors.append(f"manifest path escapes task: {path}: {relative}")
        elif not candidate.is_file():
            errors.append(f"frozen input missing: {path}: {relative}")
        elif hashlib.sha256(candidate.read_bytes()).hexdigest() != expected:
            errors.append(f"frozen hash mismatch: {path}: {relative}")


def check_spec(task: Path, errors: list[str]) -> None:
    try:
        spec = json.loads((task / "case.json").read_text(encoding="utf-8"))
        for key in ("editable", "queries", "knowledge", "rules"):
            items = spec[key]
            if not isinstance(items, list) or not items or len(items) != len(set(items)) or any(
                not isinstance(item, str) or not item.strip() for item in items
            ):
                raise ValueError(f"invalid {key}")
        seed = (task / "seed").resolve()
        for item in spec["editable"]:
            path = seed / item
            if not path.is_file() or not path.resolve().is_relative_to(seed) or path.relative_to(seed).as_posix() != item:
                raise ValueError(f"invalid editable path {item}")
            if ".." in Path(item).parts or path.is_symlink():
                raise ValueError(f"unsafe editable path {item}")
        if any(not re.fullmatch(r"CJ-[A-Z]+-(?:[0-9]{2}|N[0-9]+)", r) for r in spec["rules"]):
            raise ValueError("invalid rule identifier")
        source = (task / f"{task.name}_test.cj").read_text(encoding="utf-8")
        count = len(re.findall(r"(?m)^\s*@Test\s+func\b", source))
        if not count or count != spec["tests"] or f"要求 {count} 个行为测试" not in (task / "task.md").read_text(encoding="utf-8"):
            raise ValueError("test count differs between spec, task and frozen tests")
    except (OSError, KeyError, TypeError, ValueError) as exc:
        errors.append(f"{task.name}/case.json: {exc}")


def compare_lock(tasks, locked, errors):
    actual = {task.name: fingerprint(task) for task in tasks}
    for name in sorted(actual.keys() | locked.keys()):
        if actual.get(name) != locked.get(name):
            errors.append(f"task inputs changed: {name}")
    return actual


def check_frozen_tests(tasks, errors, sdk):
    """Verify discovery and counts offline. Use only temporary copies for the SDK parser."""
    tests = []
    for task in tasks:
        sources = sorted([*task.glob("*_test.cj"), *task.glob("frozen/tests/*.cj")])
        if not sources:
            errors.append(f"missing frozen test sources: {task.name}")
        if task.name in CLI_TESTS:
            expected = task / f"{task.name}_test.cj"
            if sources != [expected]:
                errors.append(f"expected one CLI test file: {expected.name}")
                continue
            text = expected.read_text(encoding="utf-8-sig")
            count = len(re.findall(r"(?m)^\s*@(?:Test|TestCase)\s+func\b", text))
            if count != CLI_TESTS[task.name]:
                errors.append(f"CLI test count differs: {task.name} ({count})")
        tests.extend(sources)
    if not sdk or errors:
        return
    try:
        version = subprocess.check_output(["cjfmt", "-v"], text=True, timeout=15)
        if not re.search(r"(?<![\d.])1\.0\.6(?![\d.])", version):
            errors.append("expected cjfmt 1.0.6")
            return
        for source in tests:
            with tempfile.TemporaryDirectory() as tmp:
                shutil.copyfile(source, Path(tmp) / source.name)
                child = subprocess.run(["cjfmt", "-f", source.name, "-o", "formatted.cj"], cwd=tmp,
                                       text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=30)
                # cjfmt 1.0.6 can produce a file and return zero on a parse error.
                output = ANSI.sub("", child.stdout)
                result = Path(tmp) / "formatted.cj"
                if (child.returncode or re.search(r"(?im)^\s*(error|warning)\s*:", output)
                        or not result.is_file() or not result.stat().st_size):
                    errors.append(f"cjfmt diagnostic for {source.name}: {output[:400]}")
        if not errors:
            print(f"cjfmt: {len(tests)} frozen files in {len(tasks)} tasks")
    except (OSError, subprocess.SubprocessError) as exc:
        errors.append(f"cannot check frozen syntax: {exc}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--refresh-lock", action="store_true", help="record reviewed task inputs")
    parser.add_argument("--sdk", action="store_true", help="also parse frozen tests with cjfmt 1.0.6")
    args = parser.parse_args()
    root = Path(__file__).resolve().parent
    readme = (root / "README.md").read_text(encoding="utf-8")
    tasks = sorted(path for path in root.iterdir() if path.is_dir())
    errors: list[str] = []
    if len(tasks) != EXPECTED_TASKS:
        errors.append(f"expected {EXPECTED_TASKS} tasks, found {len(tasks)}")
    bounded = [task for task in tasks if (task / "case.json").is_file()]
    if len(bounded) != EXPECTED_BOUNDED:
        errors.append(f"expected {EXPECTED_BOUNDED} bounded tasks, found {len(bounded)}")
    for task in bounded:
        check_spec(task, errors)
    for task in tasks:
        if not (task / "task.md").is_file():
            errors.append(f"task.md missing: {task.name}")
        if f"`{task.name}`" not in readme:
            errors.append(f"README entry missing: {task.name}")
        if task.name.endswith(("_incremental", "_repair", "_fix")) and not (task / "seed").is_dir():
            errors.append(f"increment/repair seed missing: {task.name}")
        task_text = (task / "task.md").read_text(encoding="utf-8-sig") if (task / "task.md").is_file() else ""
        if task_text.count("```") % 2:
            errors.append(f"unbalanced Markdown fences: {task.name}/task.md")
        root_tests = list(task.glob("*test.cj"))
        if task.name not in {"auditor_incremental", "auditor_repair", "macro_native_source_auditor"}:
            if len(root_tests) != 1:
                errors.append(f"expected one root frozen test: {task.name}, found {len(root_tests)}")
        available_tests = {path.name for path in root_tests}
        available_tests.update(path.name for path in (task / "frozen" / "tests").glob("*.cj"))
        mentioned_tests = set(re.findall(r"`([A-Za-z0-9_-]+_test\.cj)`", task_text))
        for missing in sorted(mentioned_tests - available_tests):
            errors.append(f"task references missing test: {task.name}/{missing}")
        if (task / "accept.py").is_file() and "accept.py" not in task_text:
            errors.append(f"accept.py is not documented in task: {task.name}")
        has_test_command = "cjpm test" in task_text or bool(
            re.search(r"(?:cjpm\s+)?(?:clean/)?build/test(?:/run)?", task_text)
        ) or "所有 cjpm 命令成功" in task_text
        if not has_test_command and "accept.py" not in task_text:
            errors.append(f"task has no concrete test or acceptance command: {task.name}")
    for path in root.rglob("*"):
        relative = path.relative_to(root)
        if path.is_symlink():
            errors.append(f"symbolic link: {relative}")
        if FORBIDDEN_DIRECTORIES.intersection(relative.parts):
            errors.append(f"generated/reference directory present: {relative}")
        if path.is_file() and path.suffix.lower() in FORBIDDEN_SUFFIXES:
            errors.append(f"non-portable/generated file present: {relative}")
        if path.suffix.lower() == ".py":
            try:
                source = path.read_text(encoding="utf-8-sig")
                ast.parse(source, filename=str(path))
                if len(source.splitlines()) > 300:
                    errors.append(f"Python module exceeds 300 lines: {relative}")
            except (OSError, SyntaxError, UnicodeError) as exc:
                errors.append(f"invalid Python file {relative}: {exc}")
    for manifest in root.rglob("frozen-hashes.json"):
        check_manifest(manifest, errors)
    if not errors:
        check_frozen_tests(tasks, errors, args.sdk)
    lock = root / "corpus.json"
    if not errors and args.refresh_lock:
        hashes = {t.name: fingerprint(t) for t in tasks}
        lock.write_text(json.dumps(hashes, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    elif not errors:
        try:
            compare_lock(tasks, json.loads(lock.read_text(encoding="utf-8")), errors)
        except (OSError, ValueError, AttributeError) as exc:
            errors.append(f"invalid corpus.json: {exc}")
    if errors:
        for error in errors:
            print(f"ERROR: {error}", file=sys.stderr)
        return 1
    files = [path for path in root.rglob("*") if path.is_file()]
    print(
        f"PASS tasks={len(tasks)} files={len(files)} "
        f"bytes={sum(path.stat().st_size for path in files)} "
        f"manifests={sum(1 for _ in root.rglob('frozen-hashes.json'))}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
