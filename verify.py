#!/usr/bin/env python3
"""Run local regression checks without executing the knowledge base examples."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
REPORTS = ROOT / "reports"


def run(*args):
    print("+ python", *args, flush=True)
    subprocess.run(
        [sys.executable, *args],
        cwd=ROOT,
        check=True,
        env=dict(os.environ, PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1"),
    )


def compare_predictions(label, reference, current):
    """A gain elsewhere must not conceal a lost target or a new false positive."""
    changes = []
    for old, new in zip(reference["details"], current["details"], strict=True):
        if old["row"] != new["row"] or old["negative"] != new["negative"]:
            raise ValueError(f"{label}: review changed query labels")
        if new["negative"]:
            regression = not old["paths"] and bool(new["paths"])
        else:
            regression = (old["rank"] == 1 and new["rank"] != 1) or (old["rank"] and not new["rank"])
        if regression:
            changes.append(new["row"])
    if changes:
        raise ValueError(f"{label} lost previously correct results on rows {changes}")


def retrieval():
    # Keep the labeled sets disjoint. Never pass the expected paths to the CLI.
    seen_queries, seen_targets = set(), set()
    for dataset, minimum in [
        ("queries106", (211, 219, 41)),
        ("holdout106", (110, 113, 27)),
        ("blind2", (128, 128, 32)),
        ("fresh106", (48, 65, 17)),
    ]:
        path = ROOT / "scripts/tests/data" / (dataset + ".json")
        rows = json.loads(path.read_text(encoding="utf-8"))
        queries = {r["query"].casefold() for r in rows}
        targets = {p.casefold() for r in rows for p in r["relevant"]}
        if len(queries) != len(rows):
            raise ValueError(f"{dataset} contains duplicate questions")
        if seen_queries & queries or seen_targets & targets:
            raise ValueError("overlap between labeled retrieval sets")
        seen_queries.update(queries)
        seen_targets.update(targets)
        output = REPORTS / (dataset + "-check.json")
        run(
            "scripts/evaluation/benchmark106.py",
            "--dataset",
            path,
            "--output",
            output,
            "--single-samples",
            "0",
        )
        current = json.loads(output.read_text(encoding="utf-8"))["variants"]["python_hybrid"]
        name = "benchmark106.json" if dataset == "queries106" else f"{dataset}-report.json"
        reference = json.loads((ROOT / "docs/data" / name).read_text(encoding="utf-8"))
        key = path.relative_to(ROOT).as_posix()
        if reference["sha256"][key] != hashlib.sha256(path.read_bytes()).hexdigest():
            raise ValueError(f"{dataset} changed; review annotations and publish a new reference")
        compare_predictions(dataset, reference["variants"]["python_hybrid"], current)
        scores = current["overall"]
        values = tuple(scores[k] for k in ("hits_at_1", "hits_at_5", "correct_abstentions"))
        if any(x < limit for x, limit in zip(values, minimum)):
            raise ValueError(f"{dataset} retrieval regression: {values} below {minimum}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--symbols", action="store_true", help="Also scan every eligible Type.member query"
    )
    parser.add_argument("--paired", action="store_true", help="Replay independent agent reformulations")
    args = parser.parse_args()
    REPORTS.mkdir(exist_ok=True)
    run("build.py", "--check")
    run("scripts/validation/validate_structure.py", "--json", "reports/structure.json")
    run("scripts/validation/test_examples.py", "--list", "--strict", "--json", "reports/inventory.json")
    run("scripts/validation/check_fragments.py")
    run("scripts/validation/shared_examples.py")
    run("tests/language/run.py", "--check")
    run("tests/language/test_runner.py")
    run("-m", "unittest", "discover", "-s", "scripts/tests")
    run("-m", "unittest", "discover", "-s", "web")
    run("tests/api_calls/test_check_api_calls.py")
    retrieval()
    if args.symbols:
        run("scripts/evaluation/symbols106.py")
    if args.paired:
        run("scripts/evaluation/paired106.py")
        reference = json.loads((ROOT / "docs/data/paired106.json").read_text(encoding="utf-8"))
        current = json.loads((REPORTS / "paired106.json").read_text(encoding="utf-8"))
        key = "scripts/tests/data/reformulations106.json"
        if reference["sha256"][key] != current["sha256"][key]:
            raise ValueError("review changed reformulations and publish a new reference")
        for mode, previous in reference["variants"].items():
            compare_predictions(mode, previous, current["variants"][mode])
    print("Local checks passed. See docs/testing.md for SDK and browser runs.")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, subprocess.CalledProcessError) as exc:
        sys.exit(str(exc))
