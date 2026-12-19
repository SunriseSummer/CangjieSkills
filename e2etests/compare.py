"""Compare complete paired Claude Code runs. Never discard failed attempts or unmatched trials."""

import argparse
from collections import defaultdict
import json
import math
import sys
from pathlib import Path
from statistics import median, pstdev

sys.dont_write_bytecode = True

TOKEN_FIELDS = {"input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens", "output_tokens"}
COUNTERS = ("total", "turns", "searches", "queries", "characters", "checks", "failed_checks",
            "edits_after_check", "denials", "seconds")

NODE_COUNTERS = ("node_calls", "node_characters")


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def validate_verification(r):
    # A rejected tool request can appear in the transcript without ever
    # starting a check. Do not invent timing or a phase for such requests.
    commands = {"cjpm " + action for action in ("init", "clean", "build", "test", "run", "bench")}
    commands.update(("accept.py", "setup_stdx.py", "cjdb", "cjfmt", "cc", "openssl", "command"))
    phases = {"pass": {"complete"}, "os": {"environment"}, "timeout": commands, "exit": commands,
              "warning": commands, "validation": {"check demo output", "frozen input", "project files",
                                                  "missing required", "contract"}}
    checks, final = r["self_checks"], r["verification"]
    if not isinstance(checks, list):
        raise ValueError("missing self-check evidence")
    for item in [*checks, final]:
        if (not isinstance(item, dict) or set(item) != {"kind", "phase", "queue_ms", "check_ms"}
                or not all(isinstance(item[k], str) for k in ("kind", "phase"))
                or item["phase"] not in phases.get(item["kind"], ())
                or any(type(item[k]) is not int or item[k] < 0 for k in ("queue_ms", "check_ms"))):
            raise ValueError("invalid verification record")
    if (r["accepted"] != (final["kind"] == "pass")
            or (r["verified_after_edit"] and (not checks or checks[-1]["kind"] != "pass"))):
        raise ValueError("verification contradicts trial evidence")


def validate_trial(meta, r):
    if meta.get("protocol") in (6, 7, 8):
        validate_verification(r)
    if meta.get("protocol") in (7, 8):
        count, first, hits = r["target_count"], r["first_referenced"], r["referenced"]
        retrieved = r["hits"]
        if (type(count) is not int or count < 0
                or not all(isinstance(ids, list) and all(isinstance(i, str) and i for i in ids)
                           and len(ids) == len(set(ids)) for ids in (first, hits, retrieved))
                or not set(first) <= set(hits) <= set(retrieved) or len(hits) > count
                or (retrieved and not r["searches"])):
            raise ValueError("inconsistent retrieval targets")
    if type(r["passed"]) is not bool or type(r["accepted"]) is not bool:
        raise ValueError("expected Boolean outcomes")
    if meta.get("protocol") in (4, 5, 6, 7, 8) and not all(k in r for k in NODE_COUNTERS):
        raise ValueError("missing node expansion counters")
    for key in COUNTERS + (NODE_COUNTERS if meta.get("protocol") in (4, 5, 6, 7, 8) else ()):
        value = r[key]
        if key == "turns" and value is None and not r["passed"]:
            continue
        types = (float, int) if key == "seconds" else (int,)
        if type(value) not in types or value < 0 or not math.isfinite(value):
            raise ValueError(f"invalid counter: {key}")
    if any(type(n) is not int or n < 0 for n in (*r["tokens"].values(), *r["tools"].values())):
        raise ValueError("invalid token or tool counts")
    if sum(r["tokens"].values()) != r["total"] or r["failed_checks"] > r["checks"]:
        raise ValueError("inconsistent token count or checks")
    if meta.get("protocol", 1) in (2, 3, 4, 5, 6, 7, 8):
        from protocol import successful

        # One shell tool call may contain several lookup processes.
        if meta["protocol"] in (4, 5, 6, 7, 8) and (r["node_characters"] < r["node_calls"]
                                      or (not r["node_calls"] and r["node_characters"])):
            raise ValueError("inconsistent node expansion counters")
        edits = r["tools"].get("Edit", 0)
        if (r["checks"] > r["tools"].get("Bash", 0) or r["edits_after_check"] > edits
                or r["queries"] < r["searches"] or (r["verified_after_edit"] and not edits)):
            raise ValueError("tool counts do not support the reported actions")
        if (set(r["tokens"]) != TOKEN_FIELDS or (meta["protocol"] == 2 and type(r["reproduced"]) is not bool)
                or type(r["verified_after_edit"]) is not bool
                or (r["verified_after_edit"] and r["checks"] <= r["failed_checks"])
                or (r.get("reproduced") and not r["failed_checks"])
                or r["passed"] != successful(r)):
            raise ValueError("inconsistent trial evidence")
    elif meta.get("protocol", 1) != 1:
        raise ValueError("unknown measurement protocol")


def read_run(directory):
    meta = load(directory / "run.json")
    required = {"claude", "compiler", "cjpm", "prompt", "model", "cases", "skill",
                "repeat", "jobs", "harness", "stdx_zip"}
    if (required - meta.keys() or not meta["cases"]
            or any(type(meta[k]) is not int or meta[k] < 1 for k in ("repeat", "jobs"))):
        raise ValueError(f"incomplete manifest: {directory}")
    if meta.get("protocol") in (6, 7, 8) and (type(meta.get("check_jobs")) is not int
                                      or not 1 <= meta["check_jobs"] <= meta["jobs"]):
        raise ValueError("invalid compiler concurrency")
    if meta.get("protocol") in (3, 4, 5, 6, 7, 8):
        initial = meta["initial"]
        if set(initial) != set(meta["cases"]) or not all(initial.values()):
            raise ValueError("missing seed failure evidence")
    expected = {(name, rep) for name in meta["cases"] for rep in range(1, meta["repeat"] + 1)}
    if {p.name for p in directory.glob("*.json")} != {"run.json"} | {f"{n}-{i}.json" for n, i in expected}:
        raise ValueError(f"missing or extra trials: {directory}")
    rows = []
    for name, rep in sorted(expected):
        r = load(directory / f"{name}-{rep}.json")
        if (r["task"], r["repetition"], r["task_sha256"]) != (name, rep, meta["cases"][name]):
            raise ValueError(f"changed task: {name}-{rep}")
        validate_trial(meta, r)
        # Only export measurements. No workspace paths, prompts, queried identifiers or raw logs.
        row = {k: r[k] for k in (*COUNTERS, "task", "repetition", "tokens", "tools", "passed",
                                 "accepted", "status", "exit", "models")}
        if meta.get("protocol") in (4, 5, 6, 7, 8):
            row.update((k, r[k]) for k in NODE_COUNTERS)
        if meta.get("protocol") in (6, 7, 8):
            row.update(verification=r["verification"], self_checks=r["self_checks"])
        for field in ("reproduced", "verified_after_edit"):
            if field in r:
                row[field] = r[field]
        if meta.get("protocol") in (7, 8):
            row.update(target_count=r["target_count"], first_referenced=bool(r["first_referenced"]),
                       first_reference_count=len(r["first_referenced"]), reference_count=len(r["referenced"]))
        row["referenced"] = bool(r["referenced"])
        row["turns"] = r["turns"] or 0
        rows.append(row)
    return meta, rows


def describe(rows):
    totals = {key: round(sum(r[key] for r in rows), 2) for key in COUNTERS}
    if "node_calls" in rows[0]:
        totals.update((key, sum(r[key] for r in rows)) for key in NODE_COUNTERS)
        totals["lookup_characters"] = totals["characters"] + totals["node_characters"]
    if "verification" in rows[0]:
        # The shell transcript proves order relative to Edit. The verifier
        # independently records completed checks, including noncanonical
        # invocations. Never infer an edit order from the verifier alone.
        recorded = [(len(r["self_checks"]), sum(c["kind"] != "pass" for c in r["self_checks"]))
                    for r in rows]
        totals["recorded_checks"] = sum(count for count, _ in recorded)
        totals["recorded_failures"] = sum(failed for _, failed in recorded)
        totals["check_disagreements"] = sum(
            pair != (r["checks"], r["failed_checks"]) for r, pair in zip(rows, recorded, strict=True)
        )
        totals["verification_timeouts"] = sum(r["verification"]["kind"] == "timeout" for r in rows)
        totals["self_timeouts"] = sum(c["kind"] == "timeout" for r in rows for c in r["self_checks"])
        totals["queue_ms"] = sum(c["queue_ms"] for r in rows for c in [*r["self_checks"], r["verification"]])
        totals["check_ms"] = sum(c["check_ms"] for r in rows for c in [*r["self_checks"], r["verification"]])
    totals["tools"] = sum(sum(r["tools"].values()) for r in rows)
    totals["passed"] = sum(r["passed"] for r in rows)
    totals["accepted"] = sum(r["accepted"] for r in rows)
    totals["referenced"] = sum(r["referenced"] for r in rows)
    totals["trials"] = len(rows)
    if "first_referenced" in rows[0]:
        totals["labeled_trials"] = sum(r["target_count"] > 0 for r in rows)
        totals["first_referenced"] = sum(r["first_referenced"] for r in rows)
        totals["first_reference_count"] = sum(r["first_reference_count"] for r in rows)
        totals["reference_count"] = sum(r["reference_count"] for r in rows)
        totals["target_count"] = sum(r["target_count"] for r in rows)
        totals["first_clean"] = sum(r["passed"] and r["checks"] == 1 and not r["failed_checks"]
                                    and len(r["self_checks"]) == 1 for r in rows)
    for key in ("reproduced", "verified_after_edit"):
        if key in rows[0]:
            totals[key] = sum(r[key] for r in rows)
    # A timeout without usage is an unknown cost. Keep its outcome but never
    # reward the arm for a zero-charge "sample" or publish partial quantiles.
    tokens = sorted(r["total"] for r in rows)
    totals["unreported"] = sum(not n for n in tokens)
    if all(set(r["tokens"]) == TOKEN_FIELDS for r in rows):
        totals["without_cache_read"] = (None if totals["unreported"] else
                                        sum(r["total"] - r["tokens"]["cache_read_input_tokens"] for r in rows))
    if totals["unreported"]:
        totals.update(total=None, token_median=None, token_p90=None, token_sd=None)
    else:
        totals["token_median"] = median(tokens)
        totals["token_p90"] = tokens[math.ceil(.9 * len(tokens)) - 1]
        totals["token_sd"] = round(pstdev(tokens), 2)
    return totals


def compare(before, after):
    if not before or len(before) != len(after):
        raise ValueError("supply an equal, positive number of runs for both variants")
    if len({p.resolve() for p in before + after}) != 2 * len(before):
        raise ValueError("each run directory must be unique")
    groups = {}
    protocol = None
    target_counts = {}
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
                if meta.get("protocol") in (7, 8):
                    count = row["target_count"]
                    if target_counts.setdefault(row["task"], count) != count:
                        raise ValueError("inconsistent target counts for the same task")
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
