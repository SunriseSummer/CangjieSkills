"""Evaluate a candidate without touching the published scores or annotations."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

from . import gates, retrieval_guard
from .upgrade import CORPORA, LABELS, ROOT, read


def changes(previous, candidate):
    """Compare like with like. Never infer a win if row identities have changed."""
    key = "scripts/tests/data/" + candidate["dataset"]
    if previous["sha256"].get(key) != candidate["sha256"][key]:
        raise ValueError(f"{key} changed. Re-evaluate both versions against the same labels")
    lost, gained = [], []
    for old, new in zip(
        previous["variants"]["python_hybrid"]["details"],
        candidate["variants"]["python_hybrid"]["details"],
        strict=True,
    ):
        if (old["row"], old["negative"]) != (new["row"], new["negative"]):
            raise ValueError("row identity mismatch")

        def grade(item):
            if item["negative"]:
                return 0 if item["paths"] else 2
            return 2 if item["rank"] == 1 else int(bool(item["rank"]))

        if grade(new) < grade(old):
            lost.append(old["row"])
        elif grade(new) > grade(old):
            gained.append(old["row"])
    return {"lost": lost, "gained": gained}


def summarize(folder: Path):
    results = {}
    counts = Counter()
    for name in CORPORA:
        candidate = read(folder / f"{name}.json")
        previous = read(gates.REFERENCES / f"{name}.json")
        scores = candidate["variants"]["python_hybrid"]["overall"]
        delta = changes(previous, candidate)
        results[name] = {"overall": scores, **delta}
        counts.update(
            {
                k: scores[k]
                for k in ("positive", "negative", "hits_at_1", "hits_at_5", "correct_abstentions")
            }
        )
    return {"totals": dict(counts), "datasets": results}


def run():
    """Keep timing runs serial. Always save the complete evidence before reporting regressions."""
    gates.REPORTS.mkdir(exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix="benchmark-", dir=gates.REPORTS))
    print(f"Writing candidate reports to {folder}", flush=True)
    tree = gates.source_tree()

    def evaluate(script, *args):
        subprocess.run(
            [sys.executable, "-B", "scripts/evaluation/" + script + ".py", *args],
            cwd=ROOT,
            env=dict(os.environ, PYTHONUTF8="1"),
            check=True,
        )

    for name in (*CORPORA, retrieval_guard.EXTRA):
        evaluate(
            "benchmark106",
            "--rules",
            "--repeats",
            "2",
            "--single-samples",
            "10",
            "--dataset",
            LABELS / f"{name}.json",
            "--output",
            folder / f"{name}.json",
        )
    for name, flags in (("paired106", []), ("paired-challenge106", ["--challenge"]), ("sweep106", [])):
        evaluate("sweep" if name == "sweep106" else "paired106", *flags)
        shutil.copyfile(gates.REPORTS / f"{name}.json", folder / f"{name}.json")
    if gates.source_tree() != tree:
        raise ValueError("input files changed during comparison")
    summary = summarize(folder)
    gates.write(folder / "comparison.json", summary)
    gates.write(folder / "triage.json", gates.triage(folder))
    print(summary["totals"])
    print("maintenance (separate)", read(folder / f"{retrieval_guard.EXTRA}.json")["variants"]["python_hybrid"]["overall"])
    retrieval_guard.check(folder)
    if any(item["lost"] for item in summary["datasets"].values()):
        raise ValueError(f"regressions recorded in {folder / 'comparison.json'}")
