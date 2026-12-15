"""Validate option signatures and descriptions separately from compiled probes."""
from contextlib import closing
import argparse
import hashlib
import json
from pathlib import Path
import sqlite3
import tempfile

from run import DATABASE, HERE, digest, write_json
from workflows import execute, require


HELP_COMMANDS = {
    "cjc -h", "cjprof -h", "cjprof record -h", "cjprof report -h", "cjprof heap -h",
    "cjtrace-recover -h", "cjpm install -h", "cjpm uninstall -h", "cjpm bench -h", "cjdb help",
}


def help_text(folder: Path, key: str) -> str:
    if key == "cjdb help":
        commands = ("attach", "c", "n", "s", "finish", "locals", "expr", "set",
                    "wa s v", "cjthread", "log enable")
        args = [arg for cmd in commands for arg in ("-o", "help " + cmd)]
        text = execute(folder, "cjdb", "--no-lldbinit", "-b", *args)
    else:
        args = key.split()
        # The 1.0.6 profiler subcommands return 255 after printing usage.
        status = 255 if args[0] == "cjprof" and len(args) > 2 else 0
        text = execute(folder, *args, expected=status)
    return " ".join(text.split())


def main() -> int:
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--db", type=Path, default=DATABASE)
    cli.add_argument("--report", type=Path)
    args = cli.parse_args()
    manifest = HERE / "help_contracts.json"
    contracts = json.loads(manifest.read_text(encoding="utf-8"))
    require(set(contracts) == HELP_COMMANDS and all(contracts.values()), "incomplete help inventory")
    results = []
    with tempfile.TemporaryDirectory() as tmp, closing(
        sqlite3.connect(args.db.resolve().as_uri() + "?mode=ro", uri=True)
    ) as db:
        compiler = execute(Path(tmp), "cjc", "-v")
        require("Compiler: 1.0.6 (cjnative)" in compiler, compiler)
        for command, checks in contracts.items():
            output = help_text(Path(tmp), command)
            for item in checks:
                doc = item["document"]
                row = db.execute("SELECT title,summary,body FROM documents WHERE id=? AND kind='guide-leaf'",
                                 (doc,)).fetchone()
                require(row and hashlib.sha256(json.dumps(row, ensure_ascii=False).encode()).hexdigest()
                        == item["sha256"], f"review changed documentation: {doc}")
                require(item["expect"] and all(item["expect"]), f"no help contract: {doc}")
                missing = [s for s in item["expect"] if s not in output]
                results.append(dict(command=command, document=doc, missing=missing))
                if missing:
                    print(f"{command}: {doc}: {missing}")
    docs = {r["document"] for r in results}
    failed = {r["document"] for r in results if r["missing"]}
    summary = dict(contracts=len(results), documents=len(docs), failed=len(failed))
    print(json.dumps(summary))
    if args.report:
        target = args.report.resolve()
        require(target.suffix == ".json" and not target.is_relative_to(HERE) and target != args.db.resolve(),
                "choose a JSON report outside the fixture tree")
        write_json(target, dict(level="help-only", summary=summary, database_sha256=digest(args.db),
                                documents=sorted(docs-failed), results=results))
    return int(bool(failed))


if __name__ == "__main__":
    raise SystemExit(main())
