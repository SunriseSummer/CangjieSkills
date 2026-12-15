#!/usr/bin/env python3
"""Compile reviewed syntax snippets under explicit, versioned contexts.

The manifest does not contain code from the database. A test's original
snippet, metadata and example ID are required and checked before compilation.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import re
import tempfile

import test_examples as examples


MANIFEST = examples.CONTRACTS / "fragments.json"
BINDINGS = {
    "array": """let arr = [1, 2, 3]
let target = 2
let arr1 = [1]
let arr2 = [2]
let data = [1, 2, 3, 4]""",
    "arraylist": "let list = ArrayList<Int64>([3, 99])",
    "hashmap": """let map = HashMap<String, Int64>()
let otherMap = HashMap<String, Int64>()
let value = 1""",
    "hashset": """let set = HashSet<String>()
let otherSet = HashSet<String>()""",
}


def source_for(block: examples.Block, config: dict) -> str:
    """Wrap the exact database snippet, without editing its content."""
    if block.mode != "syntax" or block.language != "cangjie":
        raise ValueError(f"{block.test_id}: expected a Cangjie syntax fragment")
    if set(config) - {"context", "as_unit", "entry", "error", "import", "static"}:
        raise ValueError(f"{block.test_id}: unknown fixture setting")
    source = block.content if config.get("as_unit") else examples.syntax_source(block)
    context = config.get("context")
    if context in BINDINGS:
        if block.attrs.get("form") != "stmt":
            raise ValueError(f"{block.test_id}: bindings require a stmt fragment")
        source = "main(): Unit {\n" + BINDINGS[context] + "\n" + block.content + "\n}\n"
    elif context == "generic":
        source = "class MyList<T> {}\n" + source
    elif context == "struct":
        source = "struct S {\n" + source + "\n}\n"
    elif context is not None:
        raise ValueError(f"{block.test_id}: unknown fixture context {context}")
    if "import" in config:
        if config["import"] not in {"collection", "sync"}:
            raise ValueError(f"{block.test_id}: unknown fixture import")
        source = "import std." + config["import"] + ".*\n" + source
    if config.get("entry"):
        source += "\nmain() {}\n"
    return source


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
    keyed = {block.test_id: block for block in blocks if block.test_id}
    if not configs:
        raise ValueError("No fragment tests")
    for key, config in configs.items():
        if key not in keyed or hashes[key] != locked.get(key):
            raise ValueError(f"{key}: missing or stale fragment. Review the example lock.")
        if "error" in config and not config["error"].strip():
            raise ValueError(f"{key}: empty expected compiler diagnostic")
        yield key, links[key][0], source_for(keyed[key], config), config.get("error"), config.get("static", False)


def compile_case(case):
    key, doc, source, error, static = case
    with tempfile.TemporaryDirectory(prefix="cj-fragment-") as temp:
        directory = Path(temp)
        (directory / "fragment.cj").write_text(source, encoding="utf-8")
        options = ["--output-type=staticlib", "-o", "fragment.a"] if static else ["-o", "fragment"]
        process = examples.run_command(["cjc", "fragment.cj", *options], directory, 30)
    diagnostics = examples.ANSI_ESCAPE_RE.sub("", process.stderr)
    passed = process.returncode == 0 if error is None else (
        process.returncode == 1 and "error: " + error in diagnostics)
    return {
        "test_id": key, "document": doc, "expected_error": error,
        "status": "PASS" if passed and not process.timed_out else "FAIL",
        "exit": process.returncode, "timed_out": process.timed_out,
        "diagnostics": diagnostics, "static": static,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=examples.knowledge.DEFAULT_DB)
    parser.add_argument("--execute", action="store_true", help="Compile reviewed fragments with cjc 1.0.6")
    parser.add_argument("--jobs", type=int, choices=range(1, 9), default=1)
    parser.add_argument("--json", type=Path)
    args = parser.parse_args()
    try:
        cases = list(inventory(args.db))
    except (OSError, ValueError) as exc:
        raise SystemExit(str(exc)) from exc
    summary = {"cases": len(cases), "negative": sum(bool(c[3]) for c in cases),
               "documents": len({c[1] for c in cases})}
    report = {"summary": summary, "executed": args.execute}
    if args.execute:
        version = examples.tool_version(["cjc", "-v"])
        if not re.search(r"(?<![\d.])1\.0\.6(?![\d.])", version):
            raise SystemExit(f"Expected cjc 1.0.6, got {version!r}")
        with ThreadPoolExecutor(max_workers=args.jobs) as workers:
            results = list(workers.map(compile_case, cases))
        report.update(cjc=version, results=results)
        summary["failed"] = sum(r["status"] == "FAIL" for r in results)
        summary["with_warnings"] = sum("warning:" in r["diagnostics"] for r in results)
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
