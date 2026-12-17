"""Compare complete paired Claude Code runs. Never discard failed attempts or unmatched trials."""

import argparse
from collections import defaultdict
import json
import math
from pathlib import Path
from statistics import median, pstdev

COUNTERS = ("total", "turns", "searches", "queries", "characters", "checks", "failed_checks",
            "edits_after_check", "denials", "seconds")


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def read_run(directory):
    meta = load(directory / "run.json")
    required = {"claude", "compiler", "cjpm", "prompt", "model", "cases", "skill",
                "repeat", "jobs", "harness", "stdx_zip"}
    if required - meta.keys() or not meta["cases"] or meta["repeat"] < 1:
        raise ValueError(f"incomplete manifest: {directory}")
    expected = {(name, rep) for name in meta["cases"] for rep in range(1, meta["repeat"] + 1)}
    if {p.name for p in directory.glob("*.json")} != {"run.json"} | {f"{n}-{i}.json" for n, i in expected}:
        raise ValueError(f"missing or extra trials: {directory}")
    rows = []
    for name, rep in sorted(expected):
        r = load(directory / f"{name}-{rep}.json")
        if (r["task"], r["repetition"], r["task_sha256"]) != (name, rep, meta["cases"][name]):
            raise ValueError(f"changed task: {name}-{rep}")
        if sum(r["tokens"].values()) != r["total"]:
            raise ValueError(f"inconsistent token count: {name}-{rep}")
        # Only export measurements. No workspace paths, prompts, queried identifiers or raw logs.
        row = {k: r[k] for k in (*COUNTERS, "task", "repetition", "tokens", "tools", "passed",
                                 "accepted", "status", "exit", "models")}
        row["referenced"] = bool(r["referenced"])
        row["turns"] = r["turns"] or 0
        rows.append(row)
    return meta, rows


def describe(rows):
    totals = {key: round(sum(r[key] for r in rows), 2) for key in COUNTERS}
    totals["tools"] = sum(sum(r["tools"].values()) for r in rows)
    totals["passed"] = sum(r["passed"] for r in rows)
    totals["accepted"] = sum(r["accepted"] for r in rows)
    totals["referenced"] = sum(r["referenced"] for r in rows)
    totals["trials"] = len(rows)
    tokens = sorted(r["total"] for r in rows)
    totals["token_median"] = median(tokens)
    totals["token_p90"] = tokens[math.ceil(.9 * len(tokens)) - 1]
    totals["token_sd"] = round(pstdev(tokens), 2)
    totals["unreported"] = sum(not r["total"] for r in rows)
    return totals


def compare(before, after):
    if not before or len(before) != len(after):
        raise ValueError("supply an equal, positive number of runs for both variants")
    if len({p.resolve() for p in before + after}) != 2 * len(before):
        raise ValueError("each run directory must be unique")
    groups = {}
    protocol = None
    for arm, directories in (("before", before), ("after", after)):
        skill = None
        samples = []
        by_task = defaultdict(list)
        for i, path in enumerate(directories, 1):
            meta, rows = read_run(path)
            current = meta.pop("skill")
            if skill is not None and skill != current:
                raise ValueError(f"mixed Skill builds in {arm}")
            skill = current
            if protocol is not None and protocol != meta:
                raise ValueError("incompatible protocol, tasks, tools, model or repetitions")
            protocol = meta
            for row in rows:
                row["block"] = i
                samples.append(row)
                by_task[row["task"]].append(row)
        groups[arm] = {"skill": skill, "summary": describe(samples), "blocks": len(directories),
                       "by_task": {n: describe(rows) for n, rows in by_task.items()}, "samples": samples}
    return {"protocol": protocol, **groups}


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--before", nargs="+", type=Path, required=True)
    cli.add_argument("--after", nargs="+", type=Path, required=True)
    cli.add_argument("--out", type=Path, help="new JSON file with anonymized observations")
    args = cli.parse_args()
    try:
        result = compare(args.before, args.after)
        for arm in ("before", "after"):
            print(arm, json.dumps(result[arm]["summary"], sort_keys=True))
        print("task  before_median  after_median  passed_before  passed_after")
        for name in result["protocol"]["cases"]:
            a, b = (result[x]["by_task"][name] for x in ("before", "after"))
            print(name, a["token_median"], b["token_median"], a["passed"], b["passed"])
        if args.out:
            with args.out.open("x", encoding="utf-8") as output:
                json.dump(result, output, ensure_ascii=False, indent=2)
                output.write("\n")
    except (OSError, ValueError, TypeError, KeyError) as exc:
        cli.error(str(exc))
    return int(any(g["passed"] != g["trials"] or g["unreported"] for g in
                   (result["before"]["summary"], result["after"]["summary"])))


if __name__ == "__main__":
    raise SystemExit(main())
