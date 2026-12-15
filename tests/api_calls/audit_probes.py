"""Compile stronger independent checks for targets understated by a full-argument call."""

import argparse
import json
import re
import subprocess
import sys
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts/validation"))
from check_api_calls import DEFAULT_DB, Case, compile_package, connect, generate, split_params

RANDOM = "std.unittest.prop_test.interface.randomsource.nextgaussianfloat64"


def category(case):
    sig = case.signature
    if case.context == "macro":
        return "macro"
    if re.search(r"\btype \w+ = ", sig):
        return "alias"
    if re.search(r"\b(?:let|var|prop) ", sig.partition("(")[0]):
        return "read"
    if ".enum." in case.doc and ".value-" in case.doc:
        return "enum"
    if "operator " in sig:
        return "operator"
    if re.match(r"^(?:public )?(?:const )?(?:[A-Z]\w*|init)\(", sig):
        return "constructor"
    if "func " in sig:
        return "function"
    if "const " in sig:
        return "read"
    raise ValueError(case.signature)


def stronger_checks(case):
    sig, sep, body = case.code.partition(" { ")
    if re.search(r"\): Unit(?: where .+)?$", sig) and "recv[arg0] = arg1" not in body:
        prefix = "var recv = initial; " if body.startswith("var recv = initial; ") else ""
        value = body.removeprefix(prefix).removesuffix(" }")
        yield (
            "strict_unit",
            replace(case, code=sig + sep + prefix + "let checked: Unit = " + value + "; checked }"),
        )
    if "mut prop" in case.signature:
        m = re.fullmatch(r"\(recv: (.+?)\): (.+) \{ recv\.(\w+) \}", case.code)
        if not m:
            raise ValueError(case.doc)
        typ, value, key = m.groups()
        code = f"(v: {typ}, value: {value}): Unit {{ var temp = v; temp.{key} = value }}"
        yield "setter", replace(case, code=code)
    if " = " in case.signature and category(case) in {"function", "constructor"}:
        raw = re.search(r"\((.*?)\)\s*(?::.*)?$", case.signature.split(" where ")[0]).group(1)
        parameters = split_params(raw)
        head, args = body.removesuffix(") }").split("(", 1)
        values = split_params(args)
        kept = [arg for arg, p in zip(values, parameters, strict=True) if " = " not in p]
        if len(kept) == len(values):
            raise ValueError(case.doc)
        yield "omitted", replace(case, code=sig + sep + head + "(" + ", ".join(kept) + ") }")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--stdx", type=Path, required=True)
    args = parser.parse_args()
    stdx = args.stdx.resolve()
    if "1.0.6 (cjnative)" not in subprocess.check_output(["cjc", "-v"], text=True):
        parser.error("expected cjc 1.0.6")
    with closing(connect(args.db)) as db:
        groups = generate(db, stdx, None)
        declarations = json.loads(
            db.execute("SELECT signatures FROM documents WHERE id=?", (RANDOM,)).fetchone()[0]
        )
    if len(declarations) != 2 or " = " in declarations[0] or " = " not in declarations[1]:
        sys.exit("RandomSource must require both arguments while Random keeps its defaults")
    categories, counts = Counter(), Counter()
    by_pkg = defaultdict(list)
    seen = set()
    for pkg, items in groups.items():
        for case in items:
            if case.skip:
                if not case.skip.startswith("quarantined:"):
                    sys.exit(f"{case.doc}: {case.skip}")
                continue
            categories[category(case)] += 1
            if case.context == "macro":
                continue
            key = (pkg, case.context, case.code)
            if key in seen:
                sys.exit(f"duplicate in-package probe: {case.doc}")
            seen.add(key)
            for kind, probe in stronger_checks(case):
                counts[kind] += 1
                by_pkg[pkg].append(probe)
    with ThreadPoolExecutor(3) as pool:
        list(pool.map(lambda pkg: compile_package(pkg, by_pkg[pkg], stdx), by_pkg))
    for group in by_pkg.values():
        for probe in group:
            if probe.error:
                sys.exit(f"{probe.doc}#{probe.number}: {probe.code}: {probe.error}")
    negatives = [
        Case(RANDOM, i + 1, "", f"(r: RandomSource): Float64 {{ r.nextGaussianFloat64({s}) }}")
        for i, s in enumerate(("", "mean: 0.0", "sigma: 1.0"))
    ]
    compile_package("std.unittest.prop_test", negatives, None)
    if any("missing argument" not in c.error for c in negatives):
        sys.exit("RandomSource diagnostic changed; review both receivers")
    print(categories, counts, "expected diagnostics", len(negatives))
    if counts != {"strict_unit": 824, "setter": 435, "omitted": 182} or len(seen) != 6621:
        sys.exit("probe inventory changed; review each new coverage category")


if __name__ == "__main__":
    main()
