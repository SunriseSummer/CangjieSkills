"""Compile type mentions, generic arity and base conversions for terminal API types."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from collections import defaultdict
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/validation"))
from check_api_calls import DEFAULT_DB, Case, compile_package, connect

LEAF_TYPES = """
    SELECT id, package, signature FROM documents AS d
    WHERE kind = 'api-type'
      AND NOT EXISTS (SELECT 1 FROM documents AS child WHERE child.parent_id = d.id)
    ORDER BY id
"""
TYPE_SHAPE = re.compile(r"[a-zA-Z][a-zA-Z0-9]*(?: *<[A-Za-z0-9 ,]+>)?")


def probe(signature: str) -> str:
    """Require that an imported type can be used as documented in a typed parameter."""
    typ, _, bases = signature.partition(" <: ")
    typ = re.sub(r"^(?:(?:sealed|abstract|open) )+", "", typ)
    targets = bases.split(" & ") if bases else [typ]
    if any(not TYPE_SHAPE.fullmatch(t) for t in [typ, *targets]):
        raise ValueError(f"unrecognized terminal type contract: {signature}")

    def instantiate(value: str) -> str:
        return re.sub(r"\b(?:T|R|TReport|TReturn)\b", "Int64", value).replace(" <", "<")

    # Each local variable must accept the source type without a cast.
    checks = [f"let base{i}: {instantiate(t)} = v" for i, t in enumerate(targets)]
    return f"(v: {instantiate(typ)}): Unit {{ {'; '.join(checks)} }}"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--stdx", type=Path, required=True)
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    version = subprocess.check_output(["cjc", "-v"], text=True)
    if "Cangjie Compiler: 1.0.6 (cjnative)" not in version:
        parser.error("requires cjc 1.0.6 (cjnative)")
    stdx = args.stdx.resolve()
    if not (stdx / "stdx.net.http.cjo").exists():
        parser.error("please select the .cjo directory for stdx 1.0.6.1")
    groups = defaultdict(list)
    with closing(connect(args.db)) as db:
        for doc, pkg, sig in db.execute(LEAF_TYPES):
            if not re.fullmatch(r"stdx?(?:\.[a-zA-Z0-9_]+)+", pkg):
                raise ValueError(f"unexpected package {pkg!r}")
            groups[pkg].append(Case(doc, 1, sig, probe(sig)))
    total = sum(map(len, groups.values()))
    if total != 22:
        raise SystemExit(f"expected 22 leaf types, found {total}; review changes before updating")
    cases = []
    for package, group in groups.items():
        compile_package(package, group, stdx)
        cases.extend(vars(c) for c in group)
        for case in group:
            if case.error:
                print(f"{case.doc}: {case.error}", file=sys.stderr)
    passed = sum(not c["error"] for c in cases)
    print(f"Compiled {passed}/{total} leaf type witnesses in {len(groups)} packages")
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        with args.report.open("x", encoding="utf-8") as out:
            json.dump(
                {"version": version, "total": total, "passed": passed, "cases": cases},
                out,
                ensure_ascii=False,
                indent=2,
            )
    return int(passed != total)


if __name__ == "__main__":
    sys.exit(main())
