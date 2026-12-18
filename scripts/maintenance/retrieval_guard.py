"""Check the last reviewed row-level results in addition to the historical v3 references."""
from __future__ import annotations

import hashlib
from pathlib import Path

from .upgrade import ALL_CORPORA, LABELS, ROOT, read

BASELINE = ROOT / "docs/data/retrieval-floor106.json"
PAIRED = {"paired106": "fresh106", "paired-challenge106": "challenge106"}


def validate_ranks(rows, labels):
    """Check the actual answers, including null ranks and the abstention label."""
    for i, (row, label) in enumerate(zip(rows, labels, strict=True), 1):
        paths, targets = row["paths"], label["relevant"]
        if not isinstance(paths, list) or len(paths) > 5 or len(set(paths)) != len(paths):
            raise ValueError(f"invalid top five at row {i}")
        rank = next((n for n, path in enumerate(paths, 1) if path in targets), None)
        negative = not targets
        if (row["negative"] is not negative or row["rank"] != rank
                or type(row["rank"]) is not type(rank)):
            raise ValueError(f"inconsistent rank or label at row {i}")


def losses(rows, floor):
    """Preserve first, top two, top five and empty answers by row."""
    lower, missed = (set(floor[key]) for key in ("lower", "missed"))
    second = set(floor.get("second", ()))
    if (len(rows) != floor["count"] or lower & missed or not second <= lower
            or not (lower | missed) <= set(range(1, len(rows) + 1))):
        raise ValueError("invalid retrieval baseline or changed row count")
    lost = []
    for i, row in enumerate(rows, 1):
        if i != row["row"]:
            raise ValueError("query order changed")
        if row["negative"]:
            if row["paths"]:
                lost.append(i)
        elif i not in missed:
            limit = 1 if i not in lower else 2 if i in second else 5
            if not row["rank"] or row["rank"] > limit:
                lost.append(i)
    return lost


def check(folder: Path, *, suffix="", paired=True):
    baseline = read(BASELINE)
    for name, expected in baseline["labels"].items():
        if hashlib.sha256((LABELS / name).read_bytes()).hexdigest() != expected:
            raise ValueError(f"review changed labels: {name}")
    regressions = {}
    pairs = PAIRED if paired else ()
    for name in (*ALL_CORPORA, *pairs):
        report = read(folder / (name + ("" if name in pairs else suffix) + ".json"))
        labels = read(LABELS / (PAIRED.get(name, name) + ".json"))
        modes = ("rewritten", "alternating") if name in pairs else ("python_hybrid",)
        for mode in modes:
            key = f"{name}/{mode}"
            rows = report["variants"][mode]["details"]
            validate_ranks(rows, labels)
            lost = losses(rows, baseline["sets"][key])
            if lost:
                regressions[key] = lost
    if regressions:
        raise ValueError(f"lost first results, top-two or top-five hits or empty answers: {regressions}")
