"""Replay a fixed set of agent reformulations with the same five-result budget."""

import argparse
from contextlib import closing
from itertools import zip_longest
import json
from pathlib import Path
import sys

import benchmark106 as bench


def interleave(raw, rewritten):
    """Preserve the original first result and alternate unseen paths, at most five."""
    ranked = {}
    for pair in zip_longest(raw, rewritten):
        for path in pair:
            if path is not None:
                ranked[path] = None
    return list(ranked)[: bench.TOP_K]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--challenge", action="store_true", help="Use the reserved question pairs")
    args = parser.parse_args()
    sources = bench.SCRIPTS / "tests/data"
    if args.challenge:
        labels_path, rewrite_path = (
            sources / "challenge106.json",
            sources / "challenge-rewrites106.json",
        )
    else:
        labels_path, rewrite_path = sources / "fresh106.json", sources / "reformulations106.json"
    with closing(bench.connect()) as db:
        catalog = {
            path: {domain, "examples"} if path.startswith("examples/") else {domain}
            for path, domain in db.execute("SELECT path, domain FROM documents")
        }
    labels = bench.load_dataset(labels_path, catalog)
    words = json.loads(rewrite_path.read_text(encoding="utf-8"))
    if len(words) != len(labels) or not all(isinstance(s, str) and s.strip() == s and s for s in words):
        raise ValueError("expected one nonempty reformulation per query")
    runtime = bench.ROOT / ".agents/skills/cangjie-coding"
    inputs = [
        labels_path,
        rewrite_path,
        bench.DEFAULT_DB,
        runtime / "SKILL.md",
        Path(__file__),
        Path(bench.__file__),
        *sorted((runtime / "scripts").rglob("*.py")),
    ]
    hashes = {p: bench.digest(p) for p in inputs}
    command = [
        sys.executable,
        "-I",
        "-B",
        str(runtime / "scripts/search_docs.py"),
        "--max-results",
        str(bench.TOP_K),
        "--json",
        "--strategy",
        "hybrid",
    ]
    raw, rewritten, pairs = [], [], []
    for item, words_2 in zip(labels, words, strict=True):
        query = {"query": item["query"], "domain": item.get("domain")}
        batch = [query]
        if words_2 != item["query"]:
            batch.append(dict(query, query=words_2))
        hits, _ = bench.run_batch(command, batch, False, catalog)
        raw.append(hits[0])
        rewritten.append(hits[-1])
        pairs.append(interleave(hits[0], hits[-1]))
    runs = {"original": raw, "rewritten": rewritten, "alternating": pairs}
    results = {name: bench.score(labels, hits) for name, hits in runs.items()}
    if any(bench.digest(p) != digest for p, digest in hashes.items()):
        raise ValueError("benchmark inputs changed")
    report = {
        "sha256": {p.relative_to(bench.ROOT).as_posix(): h for p, h in hashes.items()},
        "top_k": bench.TOP_K,
        "variants": results,
    }
    for name, result in results.items():
        print(name, json.dumps(result["overall"]))
    name = "paired-challenge106.json" if args.challenge else "paired106.json"
    out = bench.ROOT / "reports" / name
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
