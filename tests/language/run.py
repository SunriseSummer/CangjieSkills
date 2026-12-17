"""Check language rules, compiler rejections and Linux SDK workflows against reviewed sources."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile

from workflows import WORKFLOWS, execute, require

HERE = Path(__file__).resolve().parent
DATABASE = HERE.parents[1] / ".agents/skills/cangjie-coding/references/knowledge.sqlite3"
LOCK = HERE / "lock.json"


def digest(path: Path) -> str:
    with path.open("rb") as source:
        return sha256(source.read()).hexdigest()


def write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


@dataclass(frozen=True)
class Case:
    mode: str
    name: str
    documents: tuple[str, ...]
    expected: tuple[str, ...]

    def test(self, root: Path) -> None:
        if self.mode == "workflow":
            folder, routine = WORKFLOWS[self.name]
            routine(Path(shutil.copytree(HERE / folder, root / folder)))
            return
        source = HERE / self.mode / (self.name + ".cj")
        shutil.copy(source, root)
        if self.mode == "run":
            shutil.copy(HERE / "check.cj", root)
            diagnostics = execute(root, "cjc", "--diagnostic-format=noColor", "check.cj",
                                  source.name, "-o", "sample")
            require("warning:" not in diagnostics, diagnostics)
            output = execute(root, "./sample")
            require(tuple(output.splitlines()) == self.expected,
                    f"expected markers {self.expected}, received {output!r}")
        else:
            flags = ["--compile-macro"] if self.name == "private_macro" else ["--output-type=staticlib"]
            if self.name == "private_file":
                shutil.copy(HERE / "reject/helper.cj", root)
                flags.append("helper.cj")
            diagnostics = execute(root, "cjc", "--diagnostic-format=noColor", *flags,
                                  source.name, expected=1)
            require("error:" in diagnostics and source.name in diagnostics
                    and self.expected[0] in diagnostics, diagnostics)

    def result(self) -> dict:
        report = dict(mode=self.mode, name=self.name, documents=self.documents, status="PASS")
        if self.mode == "run":
            report["assertions"] = self.expected
        if self.mode == "reject":
            report["expected_diagnostic"] = self.expected[0]
        try:
            with tempfile.TemporaryDirectory(prefix="cj-rule-") as folder:
                self.test(Path(folder))
        except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as error:
            report.update(status="FAIL", error=str(error))
        return report


def inventory() -> list[Case]:
    rules = json.loads((HERE / "rules.json").read_text(encoding="utf-8"))
    for mode in ("run", "reject"):
        files = {f.stem for f in (HERE / mode).glob("*.cj")} - {"helper"}
        require(files == set(rules[mode]), f"check {mode} fixtures and rules.json")
    require(set(WORKFLOWS) == set(rules["workflows"]), "unmapped workflow")
    cases = []
    for name, markers in rules["run"].items():
        ids = {doc for items in markers.values() for doc in items}
        require(markers and all(markers.values()), f"unmapped assertion in {name}")
        cases.append(Case("run", name, tuple(sorted(ids)), tuple(markers)))
    for name, spec in rules["reject"].items():
        require(bool(spec["diagnostic"].strip()), f"empty expected error in {name}")
        cases.append(Case("reject", name, tuple(spec["documents"]), (spec["diagnostic"],)))
    for name, docs in rules["workflows"].items():
        cases.append(Case("workflow", name, tuple(docs), ()))
    require(all(case.documents for case in cases), "empty document selection")
    return cases


def fingerprints(cases: list[Case], database: Path) -> dict[str, str]:
    """Bind reviewed inputs to both content and executable fixtures. No code from the DB is run."""
    result = {}
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("BEGIN")
        require(dict(db.execute("SELECT * FROM meta"))["cangjie_version"] == "1.0.6",
                "expected Cangjie 1.0.6")
        for doc in sorted({d for case in cases for d in case.documents}):
            fields = db.execute("""SELECT title,summary,body,availability FROM documents
                WHERE id=? AND kind='guide-leaf'""", (doc,)).fetchone()
            require(fields is not None and fields[3] != "quarantined", f"missing or unavailable: {doc}")
            result[doc] = sha256(json.dumps(fields, ensure_ascii=False).encode()).hexdigest()
    files = [HERE / "rules.json", HERE / "check.cj", HERE / "workflows.py",
             HERE / "engineering.py", HERE / "tool_support.py"]
    for folder in ("run", "reject", "tools", "ffi", "macros"):
        files.extend(p for p in (HERE / folder).rglob("*") if p.is_file())
    for path in sorted(files):
        result[path.relative_to(HERE).as_posix()] = digest(path)
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=DATABASE)
    parser.add_argument("--jobs", type=int, choices=range(1, 9), default=2)
    parser.add_argument("--report", type=Path, help="JSON output under a temporary or reports directory")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--refresh-lock", action="store_true", help="record reviewed inputs only")
    mode.add_argument("--check", action="store_true", help="validate the inventory and lock without executing")
    args = parser.parse_args()
    cases = inventory()
    current = fingerprints(cases, args.db)
    if args.refresh_lock:
        write_json(LOCK, current)
        print("Updated the review lock. No fixtures were executed.")
        return 0
    previous = json.loads(LOCK.read_text(encoding="utf-8"))
    changed = [k for k in sorted(current.keys() | previous.keys()) if current.get(k) != previous.get(k)]
    require(not changed, "review changes before running language probes: " + ", ".join(changed))
    if args.check:
        print(f"Reviewed inventory: {len(cases)} cases, {len({d for c in cases for d in c.documents})} documents")
        return 0
    if args.report:
        target = args.report.resolve()
        require(target.suffix == ".json" and target != args.db.resolve() and not target.is_relative_to(HERE),
                "choose a JSON report outside the fixture tree")
    version = execute(HERE, "cjc", "-v")
    require("Compiler: 1.0.6 (cjnative)" in version and "x86_64-unknown-linux-gnu" in version,
            "requires Cangjie 1.0.6 cjnative on Linux x86-64")
    require("Manager: 1.0.6" in execute(HERE, "cjpm", "-v"), "requires cjpm 1.0.6")
    initial = digest(args.db)
    with ThreadPoolExecutor(max_workers=args.jobs) as workers:
        results = list(workers.map(Case.result, cases))
    require(initial == digest(args.db) and current == fingerprints(cases, args.db),
            "inputs changed while running")
    failures = [row for row in results if row["status"] == "FAIL"]
    for row in failures:
        print(f"{row['name']}: {row['error']}", file=sys.stderr)
    docs = sorted({doc for row in results if row["status"] == "PASS" for doc in row["documents"]})
    summary = dict(cases=len(cases), passed=len(results)-len(failures), failed=len(failures), documents=len(docs))
    print(json.dumps(summary))
    if args.report:
        write_json(args.report, dict(summary=summary, documents=docs, results=results,
                                     compiler=version.strip(), database_sha256=initial, lock_sha256=digest(LOCK)))
    return int(bool(failures))


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, sqlite3.Error, RuntimeError, subprocess.TimeoutExpired) as exc:
        sys.exit(str(exc))
