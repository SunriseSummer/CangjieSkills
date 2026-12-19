"""Audit inherited members and two-step lookups independently of the routing code."""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from contextlib import closing
import json
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

from knowledge import connect
from validation import check_api_calls as probes


def catalog(db):
    """Retain nonpublic and ambiguous names as tombstones so a base cannot supply them."""
    types = {}
    members = defaultdict(dict)
    results = {}
    for row in db.execute("SELECT id, package, title, signature FROM documents "
                          "WHERE kind='api-type' AND availability='documented' ORDER BY id"):
        name = row["title"]
        if name.isidentifier() and name[0].isupper():
            key = row["package"], name
            types[key] = None if key in types else row
    for row in db.execute("SELECT id, parent_id, title, signatures, availability FROM documents "
                          "WHERE kind IN ('api-member','api-member-index') ORDER BY id"):
        owner = members[row["parent_id"]]
        name = row["title"].rsplit(".", 1)[-1]
        signatures = json.loads(row["signatures"])
        visible = (name not in owner and name != "init" and row["availability"] == "documented"
                   and re.fullmatch(r"[a-z_]\w*", name, re.ASCII) and signatures
                   and not any(re.search(r"\b(private|internal|protected|static)\b", sig) for sig in signatures))
        owner[name] = row["id"] if visible else None
        if visible:
            endings = {s.rsplit(": ", 1)[-1] for s in signatures}
            if len(endings) == 1:
                result = endings.pop()
                if result.startswith("Option<") and result.endswith(">"):
                    result = "?" + result[7:-1]
                results[row["id"]] = result.removeprefix("?"), result.startswith("?")
    return types, members, results


def inherited(types, members):
    """Every nearer declaration shadows its ancestors."""
    for (pkg, name), child in sorted(types.items()):
        if not child:
            continue
        current = child
        visited = {name}
        masked = set(members[child["id"]])
        while True:
            parent = (current["signature"] or "").partition("<:")[2].strip()
            if parent in visited or not (current := types.get((pkg, parent))):
                break
            visited.add(parent)
            base = members[current["id"]]
            for action, doc in base.items():
                if doc and action not in masked:
                    yield f"{pkg}.{name}.{action}", doc, child, len(visited) - 1
            masked.update(base)


def chains(types, members, results):
    """For each unambiguous result type different from its receiver, rotate over its members."""
    targets = defaultdict(list)
    for (_, name), row in types.items():
        targets[name].append(row)
    cursors = Counter()
    for (pkg, name), owner in sorted(types.items()):
        if not owner:
            continue
        for action, first in sorted(members[owner["id"]].items()):
            if first not in results:
                continue
            end, optional = results[first]
            if name == end or len(targets[end]) != 1 or not (target := targets[end][0]):
                continue
            choices = sorted((m, doc) for m, doc in members[target["id"]].items() if doc)
            if choices:
                suffix, second = choices[cursors[end] % len(choices)]
                cursors[end] += 1
                yield f"{pkg}.{name}.{action}.{suffix}", [first, second], optional


def compile_calls(db, cases, stdx):
    """Typecheck each base signature with the actual child as the receiver."""
    groups = defaultdict(list)
    for query, doc, child, _ in cases:
        row = db.execute("SELECT body FROM documents WHERE id=? AND kind='api-member'", (doc,)).fetchone()
        signatures = list(probes.FENCE.finditer(row["body"])) if row else []
        if not signatures:
            raise ValueError(f"no concrete signature for {query}")
        for i, match in enumerate(signatures, 1):
            case = probes.Case(query, i, " ".join(match[1].split()))
            pkg = child["package"]
            probes.synthesize(case, pkg, {**child, "kind": "api-type"}, "")
            if not case.code or case.context or f"recv: {child['title']}" not in case.code:
                raise ValueError(f"unexpected receiver or context for {query}")
            groups[pkg].append(case)
    for pkg, items in groups.items():
        probes.compile_package(pkg, items, stdx)
        for case in items:
            if case.error or case.skip:
                raise ValueError(f"{case.doc} signature {case.number}: {case.error or case.skip}")
    return sum(map(len, groups.values()))


def lookup(cases, script):
    for start in range(0, len(cases), 32):
        batch = cases[start:start + 32]
        cmd = [sys.executable, "-I", "-B", "-S", script, "--json", "--max-results", "5"]
        for query, *_ in batch:
            cmd.extend(["--query", query])
        payload = json.loads(subprocess.check_output(cmd, timeout=120))
        results = [payload] if len(batch) == 1 else [r["results"] for r in payload["queries"]]
        yield from zip(batch, results, strict=True)


def evaluate(bases, paths, script):
    counts = Counter(queries=len(bases), chains=len(paths))
    for (_, doc, _, depth), rows in lookup(bases, script):
        rank = next((i for i, row in enumerate(rows, 1) if row["id"] == doc), 0)
        counts[f"depth_{depth}"] += 1
        counts["first"] += rank == 1
        counts["top5"] += rank > 0
    for (_, expected, optional), rows in lookup(paths, script):
        matched = [row["id"] for row in rows[:2]] == expected
        counts["ordered"] += matched
        counts["optional"] += optional
        counts["correct_unwrap"] += matched and (("unwrap-option" in rows[1].get("evidence", ())) == optional)
    return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkout", type=Path, default=ROOT)
    parser.add_argument("--stdx", type=Path, help="also compile with cjc and this dynamic/stdx directory")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    with closing(connect()) as db:
        types, members, results = catalog(db)
        cases = list(inherited(types, members))
        paths = list(chains(types, members, results))
        script = args.checkout.resolve() / ".agents/skills/cangjie-coding/scripts/search_docs.py"
        stats = evaluate(cases, paths, script)
        if args.stdx:
            stats["compiled"] = compile_calls(db, cases, args.stdx.resolve())
        print(json.dumps(stats, sort_keys=True))
        if args.check and (len(cases) < 591 or stats["first"] != len(cases)
                           or len(paths) < 974 or stats["correct_unwrap"] != len(paths)):
            parser.error("review changed declaration coverage")


if __name__ == "__main__":
    main()
