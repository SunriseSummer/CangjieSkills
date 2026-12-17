#!/usr/bin/env python3
"""Run local regression checks without executing the knowledge base examples."""

import argparse
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPORTS = ROOT / "reports"
REFERENCES = ROOT / "docs/data/v3"
sys.path.insert(0, str(ROOT / "scripts"))
from maintenance.upgrade import CORPORA
from maintenance import retrieval_guard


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
    # Workflow and maintenance cases may revisit targets. No query may repeat.
    seen_queries, seen_targets = set(), set()
    for dataset in (*CORPORA, retrieval_guard.EXTRA):
        path = ROOT / "scripts/tests/data" / (dataset + ".json")
        rows = json.loads(path.read_text(encoding="utf-8"))
        queries = {r["query"].casefold() for r in rows}
        targets = {p.casefold() for r in rows for p in r["relevant"]}
        if len(queries) != len(rows):
            raise ValueError(f"{dataset} contains duplicate questions")
        if seen_queries & queries or (dataset not in {"workflows106", retrieval_guard.EXTRA} and seen_targets & targets):
            raise ValueError("overlap between labeled retrieval sets")
        seen_queries.update(queries)
        if dataset not in {"workflows106", retrieval_guard.EXTRA}:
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
        if dataset == retrieval_guard.EXTRA:
            continue  # Separate maintenance sample, no historical v3 file.
        current = json.loads(output.read_text(encoding="utf-8"))["variants"]["python_hybrid"]
        reference = json.loads((REFERENCES / f"{dataset}.json").read_text(encoding="utf-8"))
        key = path.relative_to(ROOT).as_posix()
        if reference["sha256"][key] != hashlib.sha256(path.read_bytes()).hexdigest():
            raise ValueError(f"{dataset} changed; review annotations and publish a new reference")
        compare_predictions(dataset, reference["variants"]["python_hybrid"], current)


def paired():
    for name, file, flags in [
        ("paired106", "reformulations106", []),
        ("paired-challenge106", "challenge-rewrites106", ["--challenge"]),
    ]:
        run("scripts/evaluation/paired106.py", *flags)
        reference = json.loads((REFERENCES / f"{name}.json").read_text(encoding="utf-8"))
        current = json.loads((REPORTS / f"{name}.json").read_text(encoding="utf-8"))
        key = f"scripts/tests/data/{file}.json"
        if reference["sha256"][key] != current["sha256"][key]:
            raise ValueError("review changed reformulations and publish a new reference")
        for mode, previous in reference["variants"].items():
            compare_predictions(f"{name}/{mode}", previous, current["variants"][mode])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--symbols", action="store_true", help="Also scan every eligible Type.member query"
    )
    parser.add_argument(
        "--paired", action="store_true", help="Replay fixed development and reserved question pairs"
    )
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
        paired()
    retrieval_guard.check(REPORTS, suffix="-check", paired=args.paired)
    print("Local checks passed. See docs/testing.md for SDK and browser runs.")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, subprocess.CalledProcessError) as exc:
        sys.exit(str(exc))
