"""Check the last reviewed row-level results in addition to the historical v3 references."""
from __future__ import annotations

import hashlib
from pathlib import Path

from .upgrade import CORPORA, LABELS, ROOT, read

EXTRA = "maintenance106"
BASELINE = ROOT / "docs/data/retrieval-floor106.json"


def losses(rows, floor):
    """Require first or empty by default. A known non-first hit must still be in the top five."""
    lower, missed = (set(floor[key]) for key in ("lower", "missed"))
    if (len(rows) != floor["count"] or lower & missed
            or not (lower | missed) <= set(range(1, len(rows) + 1))):
        raise ValueError("invalid retrieval baseline or changed row count")
    lost = []
    for i, row in enumerate(rows, 1):
        if i != row["row"]:
            raise ValueError("query order changed")
        if row["negative"]:
            if row["paths"]:
                lost.append(i)
        elif i not in missed and (not row["rank"] or (i not in lower and row["rank"] != 1)):
            lost.append(i)
    return lost


def check(folder: Path, *, suffix="", paired=True):
    baseline = read(BASELINE)
    for name, expected in baseline["labels"].items():
        if hashlib.sha256((LABELS / name).read_bytes()).hexdigest() != expected:
            raise ValueError(f"review changed labels: {name}")
    regressions = {}
    pairs = ("paired106", "paired-challenge106") if paired else ()
    for name in (*CORPORA, EXTRA, *pairs):
        report = read(folder / (name + ("" if name.startswith("paired") else suffix) + ".json"))
        modes = ("rewritten", "alternating") if name.startswith("paired") else ("python_hybrid",)
        for mode in modes:
            key = f"{name}/{mode}"
            lost = losses(report["variants"][mode]["details"], baseline["sets"][key])
            if lost:
                regressions[key] = lost
    if regressions:
        raise ValueError(f"lost first results, top-five hits or empty answers: {regressions}")
