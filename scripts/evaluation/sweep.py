"""Generate deterministic catalog checks from SQLite, independent of the labeled questions."""

from __future__ import annotations

import argparse
from collections import defaultdict
from contextlib import closing
import hashlib
import json
from pathlib import Path
import re
import sys

import benchmark106 as bench

ROOT = bench.ROOT
REFERENCE = ROOT / "docs/data/v3/sweep106.json"


def clean(text):
    text = re.sub(r"^\d+(?:\.\d+)*[. ]*", "", text)
    return re.sub(r"[\\`]", "", text).strip()


def derive(db):
    """Titles, excerpts and qualified declarations are distinct regression tasks."""
    catalog = {r["id"]: r for r in db.execute("SELECT * FROM documents ORDER BY id")}
    inputs = defaultdict(set)
    packages = set()
    for doc, row in catalog.items():
        if row["availability"] != "documented":
            continue
        kind = row["kind"]
        if kind == "guide-leaf":
            title = clean(row["title"])
            topic = catalog[".".join(doc.split(".")[:2])]
            context = clean(topic["title"])
            parent = clean(catalog[row["parent_id"]]["title"])
            if parent != context:
                context += " " + parent
            inputs["headings", row["domain"], f"{context} {title}"].add(row["path"])
        if kind == "api-package":
            packages.add(row["package"])
        if kind not in {"api-member", "api-member-index"}:
            continue
        match = re.fullmatch(r"([A-Z]\w*)(?:<[^.]*>)?\.([A-Za-z_]\w*)", row["title"], re.ASCII)
        if not match:
            continue
        owner, name = match.groups()
        if kind == "api-member" and catalog[row["parent_id"]]["kind"] == "api-member-index":
            continue
        package = row["package"]
        domain = row["domain"]
        inputs["declarations", domain, f"{package}.{owner}.{name} 的声明是什么？"].add(row["path"])
        clause = clean(re.split(r"[。！？；\n]", row["summary"])[0])
        if 8 <= len(clause) <= 58 and name.lower() not in clause.lower() and "链接" not in clause:
            inputs["excerpts", domain, f"{package}.{owner} 中哪个成员可以{clause}？"].add(row["path"])

    for pkg in sorted(packages):
        for member in ("missingOperationForAudit", "missingPropertyForAudit"):
            if db.execute(
                "SELECT 1 FROM documents WHERE package=? AND instr(body,?) LIMIT 1", (pkg, member)
            ).fetchone():
                raise ValueError(f"synthetic negative collides with {pkg}")
            inputs["absent", pkg.split(".")[0], f"{pkg}.{member} 的参数表"].clear()
    output = []
    for (task, domain, query), paths in sorted(inputs.items()):
        # Do not reward guessing when two members share one description.
        if task == "excerpts" and len(paths) != 1:
            continue
        output.append(dict(query=query, category=task, domain=domain, relevant=sorted(paths)))
    return output


def digest(rows):
    return hashlib.sha256(json.dumps(rows, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def evaluate(rows, checkout):
    """Call the same CLI as the installed user. No paths or categories enter the subprocess."""
    skill = checkout / ".agents/skills/cangjie-coding"
    db = skill / "references/knowledge.sqlite3"
    if bench.digest(db) != bench.digest(bench.DEFAULT_DB):
        raise ValueError("both catalogs must be identical for a paired sweep")
    with closing(bench.connect(db)) as conn:
        catalog = {
            p: {domain, "examples"} if p.startswith("examples/") else {domain}
            for p, domain in conn.execute("SELECT path,domain FROM documents")
        }
    args = argparse.Namespace(repeats=1, single_samples=0, batch_size=64)
    cmd = [
        sys.executable,
        "-B",
        "-I",
        str(skill / "scripts/search_docs.py"),
        "--json",
        "--max-results",
        "5",
    ]
    result = bench.evaluate(cmd, False, rows, catalog, args)
    misses = []
    for row, sample in zip(rows, result["details"], strict=True):
        if sample["rank"] == 1 or (sample["negative"] and not sample["paths"]):
            continue
        misses.append([sample["row"], sample["rank"]])
    return dict(
        database_sha256=bench.digest(db),
        inventory_sha256=digest(rows),
        questions=len(rows),
        by_category=result["by_category"],
        overall=result["overall"],
        non_first=misses,
    )


def check(report, reference):
    if report["inventory_sha256"] != reference["inventory_sha256"]:
        raise ValueError("sweep inputs changed; regenerate and review the catalog diff")
    old = dict(reference["non_first"])
    lost = [i for i, rank in report["non_first"] if i not in old or (old[i] and not rank)]
    if lost:
        raise ValueError(f"lost first result, top-five hit or empty answer at rows {lost[:25]}")


def check_history(report, rows, floor, reference):
    """Verify both inventories, even when reviewed excerpt corrections reorder the questions."""
    if digest(rows) != report["inventory_sha256"]:
        raise ValueError("sweep inputs changed since scoring")
    check(report, floor)
    # New excerpts must pass today's floor. Only the original questions can
    # also be checked against the immutable v3 inventory and its row order.
    additions = set(floor.get("added_excerpts", ()))
    if any(type(i) is not int or not 1 <= i <= len(rows) or rows[i - 1]["category"] != "excerpts"
           for i in additions):
        raise ValueError("invalid added excerpt")
    # Restore only old question text. Categories, scopes and answer labels must still
    # match the immutable v3 digest, and results follow their questions through the sort.
    edits = floor.get("v3_queries", {})
    previous = [dict(row, query=edits.get(str(i), row["query"])) for i, row in enumerate(rows, 1)]
    order = sorted((i for i in range(len(rows)) if i + 1 not in additions), key=lambda i: (
        previous[i]["category"], previous[i]["domain"], previous[i]["query"]
    ))
    positions = {i + 1: j for j, i in enumerate(order, 1)}
    check({
        "inventory_sha256": digest([previous[i] for i in order]),
        "non_first": [[positions[i], rank] for i, rank in report["non_first"] if i not in additions],
    }, reference)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--checkout", type=Path, default=ROOT)
    cli.add_argument("--check", action="store_true", help="detect drift against the published run")
    cli.add_argument("--row", type=int, help="print one generated question and its labels, one-based")
    opts = cli.parse_args()
    with closing(bench.connect()) as db:
        rows = derive(db)
    if opts.row is not None:
        if not 1 <= opts.row <= len(rows):
            cli.error("row out of range")
        print(json.dumps(rows[opts.row - 1], ensure_ascii=False))
        return
    out = ROOT / "reports/sweep106.json"
    out.parent.mkdir(exist_ok=True)
    report = evaluate(rows, opts.checkout.resolve())
    print(json.dumps(report["by_category"], ensure_ascii=False))
    out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    if opts.check:
        floor = json.loads((ROOT / "docs/data/retrieval-floor106.json").read_text(encoding="utf-8"))
        check_history(report, rows, floor["sweep"], json.loads(REFERENCE.read_text(encoding="utf-8")))


if __name__ == "__main__":
    main()
