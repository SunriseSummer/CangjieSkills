#!/usr/bin/env python3
"""Verify reviewed snippets, abbreviated declarations, multi-package code and CLI examples."""
from __future__ import annotations

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from functools import partial
import json
from pathlib import Path
import re
import tempfile
import tomllib
from typing import NamedTuple

from check_api_calls import expression
import test_examples as examples

MANIFEST = examples.CONTRACTS / "fragments.json"
BINDINGS = {
    "array": """let arr = [1, 2, 3]
let target = 2
let arr1 = [1]
let arr2 = [2]
let data = [1, 2, 3, 4]""",
    "arraylist": "let list = ArrayList<Int64>([3, 99])",
    "hashmap-seeded": 'let map = HashMap<String, Int64>([("a", 1), ("b", 2), ("c", 3)])',
    "hashset-seeded": 'let set = HashSet<String>(["apple", "banana", "orange"])',
    "hashmap-pair": "let map = HashMap<String, Int64>()\nlet otherMap = HashMap<String, Int64>()",
    "hashmap-value": "let map = HashMap<String, Int64>()\nlet value = 1",
    "hashset": "let set = HashSet<String>()\nlet otherSet = HashSet<String>()",
}
PACKAGES = {
    "fullPkg": "package fullPkg\npublic let item = 1\npublic let a = 2\npublic let b = 3\npublic let other = 4",
    "pkg1": "package pkg1\npublic let x = 5",
    "pkg2": "package pkg2\npublic let y = 6",
    "p1": "package p1\npublic class C {}",
    "p2": "package p2\npublic class C {}",
}
ASSERTION_MARKER = "cjtest: all fragment assertions reached"
CJPM_INIT = ("cjpm", "init", "--name", "my_app", "--type=executable")
OWNERS = {
    "Array<Int64>", "Array<Array<Int64>>", "ArrayList<Int64>", "HashMap<Int64, Int64>",
    "HashSet<Int64>", "Mutex", "ThreadLocal<Int64>", "Future<Int64>", "Thread", "String", "global",
}


class Case(NamedTuple):
    key: str
    doc: str
    source: str
    error: str | None
    static: bool
    packages: tuple[str, ...]
    strategy: str
    assertions: int
    additional_errors: tuple[str, ...] = ()


def declarations(block: examples.Block, owner: str) -> str:
    """Instantiate every signature in a guide excerpt and type-check the resulting calls."""
    if owner not in OWNERS:
        raise ValueError(f"{block.test_id}: invalid declaration owner")
    lines = [line.partition("//")[0].strip() for line in block.content.splitlines()]
    lines = [line for line in lines if line]
    code = []
    if owner in {"Mutex", "ThreadLocal<Int64>", "Future<Int64>", "Thread"}:
        title = owner.replace("<Int64>", "<T>")
        parent = " <: UniqueLock" if owner == "Mutex" else ""
        if (len(lines) < 3 or lines[0].removeprefix("public ") != f"class {title}{parent} {{"
                or lines[-1] != "}"):
            raise ValueError(f"{block.test_id}: class excerpt does not match its receiver")
        lines = lines[1:-1]
        if parent:
            code.append("import std.sync.*")
            code.append("func asLock(x: Mutex): UniqueLock { x }")
    if owner.startswith(("ArrayList<", "HashMap<", "HashSet<")):
        code.append("import std.collection.*")
    if not lines:
        raise ValueError(f"{block.test_id}: no callable declarations")
    for i, line in enumerate(lines):
        unsafe = "unsafe" in line.partition("(")[0].split()
        sig = line.replace("unsafe ", "", 1) if unsafe else line
        body = expression(sig, "" if owner == "global" else owner, False)
        code.append(("unsafe " if unsafe else "") + f"func check{i}" + body)
    return "\n".join(code) + "\n"


def source_for(block: examples.Block, config: dict) -> str:
    """Keep code snippets intact. For declaration-only blocks build checked call sites."""
    if block.mode != "syntax" or not isinstance(config, dict):
        raise ValueError(f"{block.test_id}: expected a syntax fragment and fixture object")
    if block.language == "shell" and config == {"cjpm_init": True}:
        if block.content.strip() != " ".join(CJPM_INIT):
            raise ValueError(f"{block.test_id}: unreviewed command")
        return block.content
    if block.language != "cangjie":
        raise ValueError(f"{block.test_id}: unsupported fragment language")
    if "declarations" in config:
        if set(config) != {"declarations"}:
            raise ValueError(f"{block.test_id}: incompatible declaration settings")
        return declarations(block, config["declarations"])
    settings = {"context", "as_unit", "entry", "error", "additional_errors", "import",
                "static", "packages", "checks", "values"}
    if set(config) - settings:
        raise ValueError(f"{block.test_id}: unknown fixture setting")
    source = block.content if config.get("as_unit") else examples.syntax_source(block)
    context = config.get("context")
    checks = config.get("checks", config.get("values", []))
    if "checks" in config and "values" in config:
        raise ValueError(f"{block.test_id}: expected a single assertion strategy")
    if ("checks" in config or "values" in config) and (
        not isinstance(checks, list) or not checks or any(not isinstance(x, str) or not x.strip() for x in checks)
        or set(config) - {"checks", "values", "context", "import"} or (context is not None and context not in BINDINGS)
    ):
        raise ValueError(f"{block.test_id}: invalid assertion settings")
    if context in BINDINGS or checks:
        if block.attrs.get("form") != "stmt":
            raise ValueError(f"{block.test_id}: bindings require a stmt fragment")
        lines = ["main(): Unit {", BINDINGS.get(context, ""), block.content]
        if "values" in config:
            # Replay only the independent pure expressions in explicitly reviewed excerpts.
            expressions = [line.partition("//")[0].strip() for line in block.content.splitlines()]
            pairs = zip(filter(None, expressions), checks, strict=True)
            checks = [f"({expr}) == ({expected})" for expr, expected in pairs]
        for i, check in enumerate(checks, 1):
            lines.append(f'if (!({check})) {{ throw Exception("assertion {i} failed") }}')
        if checks:
            lines.append(f'println("{ASSERTION_MARKER}")')
        source = "\n".join(lines) + "\n}\n"
    elif context == "generic":
        source = "class MyList<T> {}\n" + source
    elif context == "struct":
        source = "struct S {\n" + source + "\n}\n"
    elif context == "callback":
        source = ("@C\nfunc cb(): Unit {}\n"
                  "func getXXCFuncPtr(): CPointer<Int8> { CPointer<Int8>(cb) }\n" + block.content)
    elif context == "imports":
        source += "\npublic let use = item + a + b + other + x + y\n"
    elif context == "package-a":
        source = "package a\n" + source
    elif context is not None:
        raise ValueError(f"{block.test_id}: unknown fixture context {context}")
    if "import" in config:
        if config["import"] not in {"collection", "sync"}:
            raise ValueError(f"{block.test_id}: unknown fixture import")
        source = "import std." + config["import"] + ".*\n" + source
    if config.get("entry"):
        source += "\nmain() {}\n"
    return source


def dependencies(block, refs, keyed):
    """Use locked siblings from the same article or a named, local support package."""
    if not isinstance(refs, list):
        raise ValueError(f"{block.test_id}: a package list is required")
    for ref in refs:
        if ref in PACKAGES:
            yield PACKAGES[ref]
            continue
        prefix, _, key = ref.rpartition(":")
        other = keyed.get(key)
        if (other is None or other.path != block.path or other.mode != "syntax"
                or other.language != "cangjie" or other is block or prefix not in {"a", "b", ""}):
            raise ValueError(f"{block.test_id}: invalid sibling package {ref}")
        yield (f"package {prefix}\n" if prefix else "") + other.content


def inventory(path: Path, manifest: Path = MANIFEST):
    docs = examples.documents(path)
    blocks, issues = examples.extract(docs.values())
    extra, links = examples.probes(examples.CONTRACTS, docs)
    blocks.extend(extra)
    issues.extend(examples.validate(blocks))
    if issues:
        raise ValueError(f"Invalid cjtest metadata: {issues[0]}")
    hashes = examples.catalog(blocks, docs, links)
    locked = json.loads(examples.LOCK.read_text(encoding="utf-8"))
    configs = json.loads(manifest.read_text(encoding="utf-8"))
    keyed = {block.test_id: block for block in blocks if block.mode == "syntax"}
    if not configs or configs.keys() != keyed.keys():
        raise ValueError(f"Syntax manifest mismatch: {sorted(configs.keys() ^ keyed.keys())}")
    for key in keyed:
        if hashes[key] != locked.get(key):
            raise ValueError(f"{key}: missing or stale fragment. Review the example lock.")
    for key, config in configs.items():
        block = keyed[key]
        source = source_for(block, config)
        errors = config.get("additional_errors", [])
        if not isinstance(errors, list) or (errors and "error" not in config):
            raise ValueError(f"{key}: unexpected secondary diagnostics")
        if "error" in config and any(not isinstance(e, str) or not e.strip() for e in [config["error"], *errors]):
            raise ValueError(f"{key}: empty expected compiler diagnostic")
        packages = tuple(dependencies(block, config.get("packages", []), keyed))
        strategy = "snippet"
        if config.get("cjpm_init"):
            strategy = "cjpm"
        elif "declarations" in config:
            strategy = "declarations"
        elif packages:
            strategy = "packages"
        yield Case(
            key, links[key][0], source, config.get("error"),
            bool(config.get("static") or strategy == "declarations"),
            packages, strategy, len(config.get("checks", config.get("values", []))), tuple(errors),
        )


def init_case(directory):
    """No shell interpolation. Only the reviewed cjpm command and build may run."""
    proc = examples.run_command(list(CJPM_INIT), directory, 30)
    if proc.returncode or proc.timed_out:
        return proc
    package = tomllib.loads((directory / "cjpm.toml").read_text(encoding="utf-8"))["package"]
    source = (directory / "src/main.cj").read_text(encoding="utf-8")
    if (package.get("name") != "my_app" or package.get("output-type") != "executable"
            or not re.search(r"(?m)^package my_app\s*$", source)):
        raise ValueError("cjpm init produced unexpected package metadata")
    return examples.run_command(["cjpm", "build"], directory, 30)


def compile_case(case: Case, *, run_assertions=False):
    diagnostics = []
    executed = False

    def invoke(command):
        process = examples.run_command(command, directory, 30)
        diagnostics.append(examples.ANSI_ESCAPE_RE.sub("", process.stderr))
        return process

    with tempfile.TemporaryDirectory(prefix="cj-fragment-") as temp:
        directory = Path(temp)
        passed = False
        for i, content in enumerate(case.packages):
            name = f"dep{i}.cj"
            (directory / name).write_text(content, encoding="utf-8")
            options = (["--compile-macro"] if content.startswith("macro package ")
                       else ["--output-type=staticlib", "-o", f"dep{i}.a"])
            process = invoke(["cjc", name, "--import-path", ".", *options])
            if process.returncode or process.timed_out:
                break
        else:
            if case.strategy == "cjpm":
                process = init_case(directory)
                diagnostics.append(examples.ANSI_ESCAPE_RE.sub("", process.stderr))
            else:
                (directory / "fragment.cj").write_text(case.source, encoding="utf-8")
                options = ["--output-type=staticlib", "-o", "fragment.a"] if case.static else ["-o", "fragment"]
                process = invoke(["cjc", "fragment.cj", "--import-path", ".", *options])
            if case.error is None:
                passed = process.returncode == 0
            else:
                actual = re.findall(r"^error: (.+)$", diagnostics[-1], re.MULTILINE)
                expected = [case.error, *case.additional_errors]
                passed = process.returncode == 1 and Counter(actual) == Counter(expected)
            if passed and case.assertions and run_assertions and not process.timed_out:
                executed = True
                process = invoke([str(directory / "fragment")])
                passed = process.returncode == 0 and process.stdout.rstrip().endswith(ASSERTION_MARKER)
                if not passed:
                    diagnostics.append("Missing completion marker or failed value check: " + process.stdout[-250:])
    return {
        "test_id": case.key, "document": case.doc, "expected_error": case.error,
        "additional_errors": list(case.additional_errors),
        "status": "PASS" if passed and not process.timed_out else "FAIL",
        "exit": process.returncode, "timed_out": process.timed_out,
        "diagnostics": "\n".join(diagnostics), "static": case.static,
        "strategy": case.strategy, "assertions": case.assertions, "ran_assertions": executed,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=examples.knowledge.DEFAULT_DB)
    parser.add_argument("--execute", action="store_true", help="Use cjc/cjpm 1.0.6, including macro expansion")
    parser.add_argument("--run-assertions", action="store_true", help="Also run reviewed statement checks")
    parser.add_argument("--jobs", type=int, choices=range(1, 9), default=1)
    parser.add_argument("--json", type=Path)
    args = parser.parse_args()
    if args.json and args.json.resolve() in {
        p.resolve() for p in (args.db, examples.knowledge.DEFAULT_DB, MANIFEST, examples.LOCK)
    }:
        parser.error("report would overwrite a protected input")
    if args.run_assertions and not args.execute:
        parser.error("--run-assertions requires --execute")
    try:
        cases = list(inventory(args.db))
    except (OSError, ValueError) as exc:
        raise SystemExit(str(exc)) from exc
    summary = {"cases": len(cases), "negative": sum(bool(c.error) for c in cases),
               "documents": len({c.doc for c in cases}),
               "declarations": sum(c.strategy == "declarations" for c in cases),
               "packages": sum(c.strategy == "packages" for c in cases),
               "cjpm": sum(c.strategy == "cjpm" for c in cases),
               "assertions": sum(c.assertions for c in cases)}
    report = {"summary": summary, "executed": args.execute}
    if args.execute:
        for tool in ("cjc", "cjpm"):
            version = examples.tool_version([tool, "-v"])
            if not re.search(r"(?<![\d.])1\.0\.6(?![\d.])", version):
                raise SystemExit(f"Expected {tool} 1.0.6, got {version!r}")
            report[tool] = version
        with ThreadPoolExecutor(max_workers=args.jobs) as workers:
            run = partial(compile_case, run_assertions=args.run_assertions)
            results = list(workers.map(run, cases))
        report.update(results=results)
        summary["failed"] = sum(r["status"] == "FAIL" for r in results)
        summary["with_warnings"] = sum("warning:" in r["diagnostics"] for r in results)
        summary["ran_assertions"] = sum(r["ran_assertions"] for r in results)
        for result in results:
            if result["status"] == "FAIL":
                print(f"FAIL {result['test_id']} {result['diagnostics'][:350]}")
    print("fragments:", json.dumps(summary))
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    return int(bool(summary.get("failed")))


if __name__ == "__main__":
    raise SystemExit(main())
