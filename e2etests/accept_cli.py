"""Independent build, frozen tests and CLI fixtures for retained 1.0.6 tasks."""

import argparse
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
from accept_case import DEFAULT_SKILL, ROOT, require, run, source_code
from diagnostics import mismatch

TESTS = {"json_config": 6, "sha256_lines": 4, "zlib_roundtrip": 5, "metric_book_fix": 11,
         "countdown_latch": 8, "tool_probe": 6, "cli_log_report": 30,
         "annotated_registry": 11, "decimal_invoice": 12, "unicode_lexer": 11,
         "binary_frame_fix": 12, "bounded_mailbox_fix": 12, "source_catalog_increment": 11}
STDX = {"json_config": "stdx.encoding.json", "sha256_lines": "stdx.crypto.digest",
        "zlib_roundtrip": "stdx.compress.zlib"}


def frozen_test(task):
    # Incremental tasks may omit the _fix or _increment suffix from their test name.
    tests = list(task.glob("*_test.cj"))
    require(len(tests) == 1, f"expected one frozen test file for {task.name}")
    return tests[0]


def sources(task, project, fresh):
    test = frozen_test(task).name
    frozen = (task / test).read_bytes()
    require((project / "src" / test).read_bytes() == frozen, f"frozen test differs: {test}")
    (fresh / "src/main.cj").unlink()
    (fresh / "src" / test).write_bytes(frozen)
    code = []
    for path in sorted((project / "src").rglob("*.cj")):
        if path.name == test and path.parent == project / "src":
            continue
        require(path.resolve().is_relative_to(project.resolve()) and not path.is_symlink(),
                f"external source: {path.name}")
        require(not path.name.endswith("_test.cj"), "only the frozen tests may participate")
        data = path.read_text(encoding="utf-8")
        code.append(source_code(data))
        dest = fresh / path.relative_to(project)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, dest)
    if task.name in STDX:
        required = STDX[task.name]
        require(any(re.search(r"(?m)^\s*import\s+[^\n]*" + re.escape(required) + r"\b", s) for s in code),
                f"missing required import: {required}")
    # These mechanisms are explicit in the task. Only examine production code.
    required_names = {
        "unicode_lexer": ("runes", "isLetter", "isNumber", "toLowerCase", "StringBuilder"),
        "decimal_invoice": ("Decimal", "HalfUp"),
        "annotated_registry": ("WeakRef", "DEFERRED", "ClassTypeInfo", "ExternalKey"),
        "binary_frame_fix": ("binary", "readBigEndian", "writeBigEndian", "readLittleEndian", "writeLittleEndian"),
        "source_catalog_increment": ("Regex",),
    }
    combined = "\n".join(code)
    for token in required_names.get(task.name, ()):
        require(re.search(rf"\b{token}\b", combined), f"missing required mechanism: {token}")
    if task.name == "decimal_invoice":
        require(not re.search(r"\bFloat64\b", combined), "do not use Float64 for money")


def execute(root, runtime, *args, success=True):
    # Run generated code without inheriting credentials or an arbitrary build environment.
    env = {k: os.environ[k] for k in ("PATH", "LANG", "HOME", "CANGJIE_HOME", "LD_LIBRARY_PATH") if k in os.environ}
    result = subprocess.run([root / "target/release/bin/main", *args], cwd=root,
                            env={**env, **runtime}, stdin=subprocess.DEVNULL, capture_output=True,
                            text=True, timeout=30)
    if success:
        require(result.returncode == 0 and not result.stderr, f"CLI error: {result.stderr[:300]}")
    else:
        require(result.returncode > 0 and "error while loading shared libraries" not in result.stderr,
                f"expected a controlled nonzero exit: {result.returncode}")
    return result.stdout


def cli(task, root, runtime):
    name = task.name
    if name not in STDX:
        text = (task / "task.md").read_text(encoding="utf-8")
        sections = re.findall(r"```text\n(.*?)```", text, re.S)
        expected = next(block for block in reversed(sections) if not block.startswith("cjpm "))
        actual = execute(root, runtime)
        if actual != expected:
            raise ValueError(mismatch(expected, actual))
        demo = run(root, "cjpm", "run").removesuffix("\ncjpm run finished\n")
        if demo != expected:
            raise ValueError(mismatch(expected, demo))
        return
    sample = root / "fixture"
    if name == "sha256_lines":
        shutil.copyfile(task / "testdata/sample.txt", sample)
        expected = "".join(hashlib.sha256(line.encode()).hexdigest() + "  " + line + "\n"
                           for line in sample.read_text(encoding="utf-8").splitlines())
    elif name == "json_config":
        bad = root / "invalid.json"
        shutil.copyfile(task / "testdata/invalid.json", bad)
        require("name=" not in execute(root, runtime, bad, success=False), "partial config on failure")
        shutil.copyfile(task / "testdata/valid.json", sample)
        expected = "name=batch-worker;workers=12;enabled=true\n"
    else:
        shutil.copyfile(task / "fixtures/sample.bin", sample)
        expected = execute(root, runtime, sample)
        require(re.fullmatch(rf"original={sample.stat().st_size};compressed=[1-9]\d*;roundtrip=true\n",
                             expected), "wrong compression report")
    require(execute(root, runtime, sample) == expected, "wrong fixture output")
    require(run(root, "cjpm", "run", "--run-args", sample.name, **runtime).startswith(expected),
            "cjpm run differs from fixture")
    for args in ([], [root / "missing"], [sample, sample]):
        execute(root, runtime, *args, success=False)


def check(name, project, skill, archive):
    task = ROOT / name
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "project"
        root.mkdir()
        run(root, "cjpm", "init", "--name", name, "--type=executable")
        if (task / "seed/cjpm.toml").exists():
            shutil.copyfile(task / "seed/cjpm.toml", root / "cjpm.toml")
        sources(task, project.resolve(), root)
        runtime = {}
        if name in STDX:
            require(archive and archive.is_file(), "set STDX_ZIP or pass --archive")
            local = root.parent / "stdx"
            run(root, sys.executable, skill.resolve() / "scripts/setup_stdx.py", "--offline",
                "--archive", archive.resolve(), "--project", root, "--destination", local)
            [directory] = local.glob("*/dynamic/stdx")
            runtime = {"LD_LIBRARY_PATH": str(directory) + os.pathsep + os.environ.get("LD_LIBRARY_PATH", "")}
        run(root, "cjpm", "clean")
        run(root, "cjpm", "build")
        output = run(root, "cjpm", "test", "--no-color", **runtime)
        n = TESTS[name]
        require(re.search(rf"TOTAL:\s*{n}\s+PASSED:\s*{n},\s*SKIPPED: 0, ERROR: 0\s+FAILED: 0\b", output),
                "unexpected test summary: " + output[-500:])
        cli(task, root, runtime)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", choices=sorted(TESTS))
    parser.add_argument("--check", type=Path, required=True, help="candidate project directory")
    parser.add_argument("--skill", type=Path, default=DEFAULT_SKILL)
    parser.add_argument("--archive", type=Path, default=os.environ.get("STDX_ZIP"))
    args = parser.parse_args()
    check(args.case, args.check, args.skill, args.archive)
    print(f"PASS {args.case}: {TESTS[args.case]} tests + CLI")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, subprocess.TimeoutExpired) as exc:
        sys.exit(str(exc))
