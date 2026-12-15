#!/usr/bin/env python3
"""Agent entry point for Cangjie knowledge maintenance, regression and delivery."""

import argparse
import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "scripts"))
from maintenance import gates, upgrade


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("doctor", help="Check release identity, SDK and available inputs")
    commands.add_parser(
        "benchmark", help="Reproduce complete scorecards and compare individual outcomes"
    )
    cache = commands.add_parser("cache", help="Verify or restore the pinned original source files")
    cache.add_argument("directory", type=Path)
    cache.add_argument(
        "--download", action="store_true", help="Fetch missing files from the release lock"
    )
    plan = commands.add_parser(
        "plan", help="Map a target release to files, sources, queries and SDK checks"
    )
    plan.add_argument("target")
    plan.add_argument("--old", type=Path)
    plan.add_argument("--new", type=Path)
    plan.add_argument(
        "--stdx-version",
        help="Generate an unverified URL and SHA-256 draft for this target stdx version",
    )
    plan.add_argument("--worktree", type=Path, help="Create a new branch in a separate checkout")
    inspect = commands.add_parser(
        "triage", help="List actual failed searches, expected paths and ranks"
    )
    inspect.add_argument(
        "--reference", action="store_true", help="Inspect the last published benchmark"
    )
    for cmd, description in (
        ("check", "Run local regression, installed Skill and catalog checks"),
        ("release", "Verify the SDK and browser, then package the tested Skill"),
    ):
        task = commands.add_parser(cmd, help=description)
        task.add_argument(
            "--resume",
            action="store_true",
            help="Reuse completed stages only with matching inputs and evidence",
        )
        if cmd == "release":
            task.add_argument(
                "--execute",
                required=True,
                action="store_true",
                help="Run reviewed examples including native code, macros, build scripts and local services",
            )
            task.add_argument("--sources", type=Path, default=os.getenv("CJ_SOURCES"))
            task.add_argument("--stdx", type=Path, default=os.getenv("STDX"))
            task.add_argument("--archive", type=Path, default=os.getenv("STDX_ZIP"))
            task.add_argument("--chromium", type=Path, default=os.getenv("CHROMIUM"))
            task.add_argument("--jobs", type=int, default=3)
    args = parser.parse_args()
    if getattr(args, "jobs", 1) < 1:
        parser.error("--jobs must be positive")
    return args


def main():
    args = parse_args()
    if args.command in ("check", "release"):
        gates.run(args)
        return
    if args.command == "benchmark":
        from maintenance import benchmark

        benchmark.run()
        return
    if args.command == "doctor":
        summary = gates.doctor()
    elif args.command == "cache":
        sys.path.insert(0, str(ROOT / "scripts/maintenance"))
        from import106 import inputs
        from knowledge import DEFAULT_DB
        from maintenance.source_delta import baseline, inventory

        sources = inputs(args.directory, args.download)
        baseline(DEFAULT_DB, inventory(args.directory))
        summary = {"verified": len(sources)}
    elif args.command == "plan":
        data = upgrade.plan(args.target, args.old, args.new, args.stdx_version)
        path = gates.REPORTS / f"upgrade-{args.target}.json"
        if args.worktree:
            upgrade.create_worktree(data, args.worktree)
        gates.write(path, data)
        summary = {
            "report": str(path),
            "branch": data["branch"],
            "files_with_version_references": len(data["pins"]),
            "delta": data["comparison"]["summary"] if data["comparison"] else None,
        }
    else:
        folder, suffix = (gates.REFERENCES, "") if args.reference else (gates.REPORTS, "-check")
        issues = gates.triage(folder, suffix)
        path = gates.REPORTS / ("reference-triage.json" if args.reference else "triage.json")
        gates.write(path, issues)
        summary = {"report": str(path), **issues["counts"]}
    print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, ImportError, sqlite3.Error, subprocess.SubprocessError) as error:
        sys.exit(str(error))
