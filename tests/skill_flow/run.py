#!/usr/bin/env python3
"""Black-box smoke tests for an independently installed Cangjie 1.0.6 Skill."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from typing import NamedTuple


ROOT = Path(__file__).resolve().parents[2]


class Case(NamedTuple):
    query: str
    document: str
    example: str
    source_sha256: str
    output: str


# These pins are independent of the automatically refreshed contract lock.
# Review changes to the code before changing a pin. Never learn pins from a test run.
CASES = (
    Case("如何统计词频", "examples.collections.hashmap-counting", "language.hashmap-counting.run",
         "664742d8905f0d7e63aecf793490039e7bfc9202aa0ebad1ab5ca8eafcc1e80a", "2\n1\n"),
    Case("递归枚举表达式树", "examples.data-model.recursive-enum",
         "examples.data-model.recursive-enum.language.recursive-enum.run",
         "f576d991986aa510f02209e958f67ba0d42eeb88ca32594b8ea86cf859a710bd", "5\n"),
    Case("AtomicInt64.fetchAdd", "std.sync.class.atomicint64.fetchadd", "api.atomic.fetchadd.run",
         "cd3b96d95ce9270d379749205cb0a074d40cf417724ce77ebcdcd7017d9a1282", "10\n15\n"),
    Case("按大端序读取 Int64", "examples.binary.big-endian",
         "examples.binary.big-endian.api.int64.read-big-endian.run",
         "6d985482cdf066b3cc0b0a22c7aa30f6b3ee7dacd63610dd31d13baa949f1c8b", "258\nbuffer too small\n"),
)


def run(cwd: Path, *argv: str) -> str:
    command = subprocess.run(argv, cwd=cwd, capture_output=True, text=True, encoding="utf-8",
                             stdin=subprocess.DEVNULL, timeout=30)
    if command.returncode:
        raise RuntimeError(f"{argv[0]} exited {command.returncode}: {command.stderr[:1500]}")
    return command.stdout


def reviewed(case: Case, hit: dict, page: dict, lock: dict) -> str:
    if any(x["id"] != case.document or x["availability"] != "documented" for x in (hit, page)):
        raise ValueError(f"{case.query}: unexpected or unavailable document")
    if hit["revision"] != page["revision"] or hit["title"] != page["title"]:
        raise ValueError(f"{case.query}: inconsistent lookup and expansion")
    # Accept exactly the two reviewed fence forms. No parameters determine the
    # executable, filesystem paths, imports, environment or command-line flags.
    body = page["content"]
    pattern = (r"^```cangjie cjtest=run id=" + re.escape(case.example) +
               r" form=unit timeout=20s\n(.*?)^```$.*?^```text cjtest=expect for=" +
               re.escape(case.example) + r" stream=stdout match=exact\n(.*?)^```$")
    matches = re.findall(pattern, body, re.MULTILINE | re.DOTALL)
    if len(matches) != 1 or body.count("cjtest=") != 2:
        raise ValueError(f"{case.document}: expected one standalone run/expect pair")
    source, expected = matches[0]
    if hashlib.sha256(source.encode()).hexdigest() != case.source_sha256 or expected != case.output:
        raise ValueError(f"{case.example}: source or expectation requires independent review")
    # Match the repository lock without importing the development harness.
    unit = [
        ["cangjie", {"cjtest": "run", "id": case.example, "form": "unit", "timeout": "20s"}, source],
        ["text", {"cjtest": "expect", "for": case.example, "stream": "stdout", "match": "exact"}, expected],
    ]
    evidence = [[case.document, page["title"], hit["summary"], body]]
    digest = hashlib.sha256(json.dumps([unit, evidence], ensure_ascii=False, sort_keys=True).encode())
    if digest.hexdigest() != lock.get(case.example):
        raise ValueError(f"{case.example}: missing or stale contract lock")
    return source


def main() -> None:
    lock = json.loads((ROOT / "tests/contracts/lock.json").read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory(prefix="cj-skill-flow-") as tmp:
        work = Path(tmp)
        skill = shutil.copytree(ROOT / ".agents/skills/cangjie-coding", work / "installed",
                                ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        if not (skill / "SKILL.md").is_file():
            raise ValueError("Missing SKILL.md")
        command = [sys.executable, "-I", "-B", str(skill / "scripts/search_docs.py"), "--json"]
        queries = [arg for case in CASES for arg in ("--query", case.query)]
        batch = json.loads(run(work, *command, "--max-results", "1", *queries))["queries"]
        hits = []
        for case, result in zip(CASES, batch, strict=True):
            if result["query"] != case.query or len(result["results"]) != 1:
                raise ValueError(f"{case.query}: expected exactly one hit")
            hit = result["results"][0]
            if hit["id"] != case.document:
                raise ValueError(f"{case.query}: wrong first hit {hit['id']}")
            hits.append(hit)
        nodes = [arg for hit in hits for arg in ("--node", hit["id"])]
        pages = json.loads(run(work, *command, "--view", "leaves", *nodes))["pages"]
        by_id = {page["id"]: page for page in pages}
        if len(pages) != len(CASES) or set(by_id) != {hit["id"] for hit in hits}:
            raise ValueError("Expansion returned missing, duplicate or unexpected pages")
        sources = [reviewed(case, hit, by_id[hit["id"]], lock)
                   for case, hit in zip(CASES, hits, strict=True)]
        # No compilation until every source and assertion has passed both gates.
        version = run(work, "cjc", "-v")
        if not re.match(r"Cangjie Compiler: 1\.0\.6(?:\s|$)", version):
            raise ValueError(f"Expected cjc 1.0.6, got {version!r}")
        for i, (case, source) in enumerate(zip(CASES, sources, strict=True)):
            directory = work / str(i)
            directory.mkdir()
            (directory / "main.cj").write_bytes(source.encode())
            binary = directory / ("demo.exe" if os.name == "nt" else "demo")
            run(directory, "cjc", "main.cj", "-o", str(binary))
            stdout = run(directory, str(binary))
            if stdout != case.output:
                raise ValueError(f"{case.example}: unexpected stdout {stdout!r}")
            print(f"PASS {case.query} -> {case.document} -> {case.example} {stdout!r}")


if __name__ == "__main__":
    main()
