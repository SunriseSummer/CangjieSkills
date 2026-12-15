#!/usr/bin/env python3
"""Compare Cangjie 1.0.6 retrieval strategies through their actual CLI protocols."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import platform
import sqlite3
import statistics
import subprocess
import sys
import time
from collections import defaultdict
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))
from knowledge import DEFAULT_DB, connect

DATA = SCRIPTS / "tests/data/queries106.json"
NATIVE = ROOT / "build/doc_router"
TOP_K = 5


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def load_dataset(path: Path, catalog: dict) -> list[dict]:
    rows = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(rows, list) or not rows:
        raise ValueError("expected a nonempty list of labeled queries")
    seen = set()
    for number, row in enumerate(rows, 1):
        query, targets = row["query"], row["relevant"]
        domain = row.get("domain")
        if not query.strip() or query.strip() != query or query in seen:
            raise ValueError(f"invalid or duplicate query at row {number}")
        seen.add(query)
        if domain not in (None, "std", "stdx", "language", "examples", "tools"):
            raise ValueError(f"invalid domain at row {number}")
        if not row["category"] or not isinstance(targets, list) or len(set(targets)) != len(targets):
            raise ValueError(f"invalid labels at row {number}")
        for target in targets:
            if target not in catalog or (domain and domain not in catalog[target]):
                raise ValueError(f"missing or out-of-domain label at row {number}: {target}")
    return rows


def parse_response(payload, batch: list[dict], native: bool, catalog: dict) -> list[list[str]]:
    """Reject protocol errors rather than crediting them as correct abstentions."""
    if isinstance(payload, list) and len(batch) == 1 and not native:
        groups = [{"query": batch[0]["query"], "results": payload}]
    else:
        groups = payload["queries"]
    if not isinstance(groups, list) or len(groups) != len(batch):
        raise ValueError("wrong number of responses")
    output = []
    for group, item in zip(groups, batch):
        if group["query"] != item["query"] or group.get("error"):
            raise ValueError(f"invalid response for {item['query']!r}")
        hits = group["paths" if native else "results"]
        if not isinstance(hits, list) or len(hits) > TOP_K:
            raise ValueError(f"invalid top-{TOP_K} response for {item['query']!r}")
        if native and group["status"] != ("ok" if hits else "no_match"):
            raise ValueError(f"unexpected native status: {group['status']}")
        paths = [(hit if native else hit["path"]).removeprefix("references/") for hit in hits]
        if len(paths) != len(set(paths)):
            raise ValueError(f"duplicate results for {item['query']!r}")
        for path in paths:
            if path not in catalog or (item.get("domain") and item["domain"] not in catalog[path]):
                raise ValueError(f"invalid or out-of-domain result: {path}")
        output.append(paths)
    return output


def run_batch(command: list[str], batch: list[dict], native: bool, catalog: dict):
    args = list(command)
    if domain := batch[0].get("domain"):
        args.extend(["--domain", domain])
    for item in batch:
        args.extend(["--query", item["query"]])
    env = dict(os.environ, PYTHONHASHSEED="0", PYTHONUTF8="1")
    start = time.perf_counter_ns()
    proc = subprocess.run(args, env=env, cwd=ROOT, capture_output=True, timeout=180)
    elapsed_ms = (time.perf_counter_ns() - start) / 1e6
    if proc.returncode:
        raise RuntimeError(f"CLI exited {proc.returncode}: {proc.stderr.decode('utf-8', 'replace')[-1500:]}")
    payload = json.loads(proc.stdout)
    if native and payload["strategy"] != command[-1]:
        raise ValueError("native backend did not run the requested strategy")
    return parse_response(payload, batch, native, catalog), elapsed_ms


def metrics(rows: list[dict]) -> dict:
    ranks = [r["rank"] for r in rows if not r["negative"]]
    n = len(ranks)
    negatives = len(rows) - n
    rejected = sum(r["negative"] and not r["paths"] for r in rows)
    hits1 = ranks.count(1)
    hits5 = sum(rank is not None for rank in ranks)
    return {
        "positive": n, "hits_at_1": hits1, "hits_at_5": hits5,
        "hit_at_1": round(hits1 / n, 6) if n else None,
        "hit_at_5": round(hits5 / n, 6) if n else None,
        "mrr_at_5": round(sum(1 / rank for rank in ranks if rank) / n, 6) if n else None,
        "negative": negatives, "correct_abstentions": rejected,
        "abstention_accuracy": round(rejected / negatives, 6) if negatives else None,
    }


def score(labels: list[dict], predictions: list[list[str]]) -> dict:
    details = []
    groups = {key: defaultdict(list) for key in ("domain", "category", "filter")}
    for number, (label, paths) in enumerate(zip(labels, predictions, strict=True), 1):
        targets = label["relevant"]
        rank = next((i for i, p in enumerate(paths, 1) if p in targets), None)
        row = {"row": number, "negative": not targets, "rank": rank, "paths": paths}
        details.append(row)
        domain = targets[0].removeprefix("api/").split("/")[0] if targets else "negative"
        groups["domain"][domain].append(row)
        groups["category"][label["category"]].append(row)
        groups["filter"][label.get("domain", "all")].append(row)
    return {
        "overall": metrics(details),
        **{"by_" + key: {name: metrics(subset) for name, subset in sorted(value.items())}
           for key, value in groups.items()},
        "details": details,
    }


def evaluate(command, native, labels, catalog, args):
    # Only like-filtered queries share a process. Preserve their original row numbers.
    groups = defaultdict(list)
    for i, item in enumerate(labels):
        groups[item.get("domain")].append(i)
    predictions = [None] * len(labels)
    totals = []
    sizes = []
    for repeat in range(args.repeats):
        total = 0
        for indexes in groups.values():
            for offset in range(0, len(indexes), args.batch_size):
                ids = indexes[offset: offset + args.batch_size]
                results, elapsed = run_batch(command, [labels[i] for i in ids], native, catalog)
                if not repeat:
                    sizes.append(len(ids))
                total += elapsed
                for i, paths in zip(ids, results, strict=True):
                    if repeat and predictions[i] != paths:
                        raise ValueError(f"non-deterministic ranking at row {i + 1}")
                    predictions[i] = paths
        totals.append(total)
    result = score(labels, predictions)
    # Whole fresh processes for single-query latency; batch amortization is a separate measure.
    n = min(len(labels), args.single_samples)
    samples = []
    for j in range(n):
        i = (2 * j + 1) * len(labels) // (2 * n)
        results, elapsed = run_batch(command, [labels[i]], native, catalog)
        if results[0] != predictions[i]:
            raise ValueError(f"single and batch rankings differ at row {i + 1}")
        samples.append({"row": i + 1, "wall_ms": round(elapsed, 3)})
    times = sorted(s["wall_ms"] for s in samples)
    result["timing"] = {
        "batch_sizes": sizes,
        "full_pass_wall_ms": [round(t, 3) for t in totals],
        "median_amortized_ms_per_query": round(statistics.median(totals) / len(labels), 3),
        "single_process_samples": samples,
        "single_p50_ms": statistics.median(times) if times else None,
        "single_p95_ms": times[math.ceil(.95 * n) - 1] if times else None,
    }
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, default=DATA)
    parser.add_argument("--output", type=Path, default=ROOT / "reports/benchmark106.json")
    parser.add_argument("--rules", action="store_true", help="Also measure the same candidates without the trained reranker")
    parser.add_argument("--native", action="store_true", help="Also test prebuilt native hybrid and tree")
    parser.add_argument("--binary", type=Path, default=NATIVE / ("cj-doc-router.exe" if os.name == "nt" else "cj-doc-router"))
    parser.add_argument("--index", type=Path, default=NATIVE / "router.idx")
    parser.add_argument("--batch-size", type=int, default=64)
    parser.add_argument("--repeats", type=int, default=1, help="Full passes per strategy")
    parser.add_argument("--single-samples", type=int, default=12, help="Evenly spaced fresh process probes, 0 to skip")
    args = parser.parse_args()
    if not 1 <= args.batch_size <= 128 or args.repeats < 1 or args.single_samples < 0:
        parser.error("batch size must be 1..128, repeats positive and single samples nonnegative")
    if args.output.resolve() in {p.resolve() for p in (args.dataset, DEFAULT_DB, DATA, args.binary, args.index)}:
        parser.error("output cannot overwrite benchmark inputs")
    with closing(connect()) as db:
        catalog = {path: {domain, "examples"} if path.startswith("examples/") else {domain}
                   for path, domain in db.execute("SELECT path, domain FROM documents")}
    labels = load_dataset(args.dataset, catalog)
    py = [sys.executable, str(SCRIPTS / "search_docs.py"), "--max-results", str(TOP_K), "--json", "--strategy"]
    specs = {"python_" + name: (py + [name], False) for name in ("baseline", "hybrid")}
    if args.rules:
        specs["python_rules"] = (py + ["rules"], False)
    inputs = [args.dataset, DEFAULT_DB, Path(__file__), SCRIPTS / "search_docs.py",
              SCRIPTS / "knowledge.py", SCRIPTS / "edition.py", *sorted((SCRIPTS / "doc_search").glob("*.py"))]
    if args.native:
        if not args.binary.is_file() or not args.index.is_file():
            parser.error("build the native router and index first with python scripts/maintenance/build_router.py")
        prefix = [str(args.binary.resolve()), "--index", str(args.index.resolve()), "--top-k", str(TOP_K), "--strategy"]
        specs.update({"native_" + name: (prefix + [name], True) for name in ("hybrid", "tree")})
        inputs.extend([args.binary, args.index])
    fingerprints = {p.resolve(): digest(p) for p in inputs}
    report = {
        "dataset": args.dataset.name, "queries": len(labels), "documents": len(catalog),
        "top_k": TOP_K, "batch_size": args.batch_size, "repeats": args.repeats,
        "sha256": {p.relative_to(ROOT).as_posix() if p.is_relative_to(ROOT) else p.name: h
                   for p, h in fingerprints.items()},
        "environment": {"system": platform.system(), "machine": platform.machine(),
                        "python": platform.python_version(), "sqlite": sqlite3.sqlite_version},
        "variants": {},
    }
    for name, (command, native) in specs.items():
        result = evaluate(command, native, labels, catalog, args)
        report["variants"][name] = result
        print(name, json.dumps(result["overall"]), "amortized_ms", result["timing"]["median_amortized_ms_per_query"], flush=True)
    if any(digest(p) != h for p, h in fingerprints.items()):
        raise RuntimeError("inputs changed while benchmarking; rerun after changes are complete")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("wrote", args.output)


if __name__ == "__main__":
    main()
