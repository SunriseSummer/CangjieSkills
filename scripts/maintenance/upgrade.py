"""Read-only upgrade planning. Map changed source sections to code, tests and queries."""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
from collections import defaultdict
from contextlib import closing
from pathlib import Path

import edition
import knowledge
from stdx_setup.errors import SetupError
from stdx_setup.policy import release_for_cjc

ROOT = Path(__file__).resolve().parents[2]
LABELS = ROOT / "scripts/tests/data"
VERSION = re.compile(
    r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)(?:-[A-Za-z0-9]+(?:[.-][A-Za-z0-9]+)*)?"
)
CORPORA = (
    "queries106",
    "holdout106",
    "blind2",
    "fresh106",
    "scenarios106",
    "workflows106",
    "challenge106",
)
# Independent evaluation sets have no original v3 reference files.
EXTRAS = (
    "maintenance106", "intent106", "bilingual106", "discovery106", "transfer106",
    "operations106", "contracts106", "integration106", "calls106", "usage106",
)
ALL_CORPORA = CORPORA + EXTRAS


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def git(*args):
    result = subprocess.run(["git", *args], cwd=ROOT, check=True, capture_output=True)
    return result.stdout.decode("utf-8").rstrip("\n")


def version_pins():
    """Find runtime, SDK, UI and historical pins without suggesting blind replacement."""
    rows = []
    for name in sorted(git("ls-files", "-z", "--cached", "--others", "--exclude-standard").split("\0")):
        if not name or name.startswith((".agents/", "docs/data/", "scripts/tests/data/")):
            continue
        path = ROOT / name
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 1_000_000:
            continue
        if (
            path.suffix not in (".py", ".js", ".html", ".toml", ".cj", ".cpp", ".md", ".json")
            and name != "SKILL"
        ):
            continue
        lines = path.read_text(encoding="utf-8").splitlines()
        matched = [i for i, line in enumerate(lines, 1) if edition.CANGJIE in line.replace(r"\.", ".")]
        if matched:
            rows.append({"file": name, "lines": matched})
    return rows


def impact(db, changed):
    """Associate each affected document with the checks that exercise it."""
    from validation import test_examples

    docs = {
        r["id"]: r for r in db.execute("SELECT id,path,kind,body,availability,parent_id FROM documents")
    }
    unknown = set(changed) - docs.keys()
    if unknown:
        raise ValueError(f"unknown document: {min(unknown)}")
    if not changed:
        return []
    queries = defaultdict(list)
    for dataset in ALL_CORPORA:
        for row, label in enumerate(read(LABELS / (dataset + ".json")), 1):
            for path in label["relevant"]:
                queries[path].append([dataset, row])
    language = read(ROOT / "tests/language/lock.json")
    corrections = defaultdict(list)
    for case in read(ROOT / "tests/api_calls/corrections.json"):
        corrections[case["doc_id"]].append(case["ordinal"])
    contracts = defaultdict(list)
    _, links = test_examples.probes(ROOT / "tests/contracts", docs)
    for test, ids in links.items():
        for doc in ids:
            contracts[doc].append(test)
    result = []
    for doc in sorted(set(changed)):
        record = docs[doc]
        blocks, errors = test_examples.extract([record])
        if errors:
            raise ValueError(f"{doc}: malformed example")
        result.append(
            {
                "id": doc,
                "parent": record["parent_id"],
                "kind": record["kind"],
                "availability": record["availability"],
                "queries": queries[record["path"]],
                "contracts": sorted(contracts[doc]),
                "language_probe": doc in language,
                "examples": sorted({b.test_id for b in blocks if b.test_id}),
                "corrected_overloads_zero_based": sorted(corrections[doc]),
            }
        )
    return result


def draft_sources(files, target, stdx):
    """Propose future URLs from an offline snapshot. Never trust these as verified provenance."""
    if not re.fullmatch(r"[0-9]+(?:[.][0-9]+){2,3}(?:-[0-9a-zA-Z]+(?:[.-][0-9A-Za-z]+)*)?", stdx):
        raise ValueError("invalid stdx version")
    urls = {}
    for key, sha in sorted(files.items()):
        if key.startswith("docs/"):
            url = f"https://cj-docs.gitcode.com/zh/{target}/" + key.removeprefix("docs/")
        elif key.startswith("extension/docs/"):
            url = (
                f"https://raw.gitcode.com/Cangjie/cangjie_stdx/raw/v{stdx}/doc/libs_stdx/"
                + key.removeprefix("extension/docs/")
            )
        elif key == "process.cj":
            url = f"https://raw.gitcode.com/Cangjie/cangjie_runtime/raw/v{target}/std/libs/std/process/process.cj"
        else:
            raise ValueError(f"unexpected source layout: {key}")
        urls[url] = sha
    return urls


def plan(target, old=None, new=None, stdx=None):
    if not VERSION.fullmatch(target) or target == edition.CANGJIE:
        raise ValueError("supply a different semantic version, e.g. 1.2.1")
    if bool(old) != bool(new) or (stdx and not new):
        raise ValueError("both --old and --new are required for a source comparison")
    try:
        hint = release_for_cjc(target).version
    except SetupError:
        hint = None
    base = digest(knowledge.DEFAULT_DB)
    report = {
        "format": 1,
        "base": edition.CANGJIE,
        "base_commit": git("rev-parse", "HEAD"),
        "database_sha256": base,
        "target": target,
        "branch": f"cangjie-{target}",
        "unverified_stdx_hint": hint,
        "pins": version_pins(),
        "workflow": "docs/agent-maintenance.md",
        "comparison": None,
    }
    if old:
        from .source_delta import compare, inventory

        delta = compare(old, new, knowledge.DEFAULT_DB)
        if stdx:
            files = inventory(new)
            encoded = json.dumps(files, sort_keys=True, separators=(",", ":")).encode()
            if hashlib.sha256(encoded).hexdigest() != delta["inventories_sha256"][1]:
                raise ValueError("candidate files changed after comparison")
            report["source_lock_draft"] = draft_sources(files, target, stdx)
        with closing(knowledge.connect()) as db:
            report["affected"] = impact(db, delta["review_ids"])
        report["comparison"] = delta
        report["unmapped_sections"] = [
            i for i, entry in enumerate(delta["declarations"], 1) if not entry["review_ids"]
        ]
        report["unmapped_files"] = [r["path"] for r in delta["files"] if not r["review_ids"]]
        report["identical_inputs"] = not (delta["files"] or delta["declarations"])
    if digest(knowledge.DEFAULT_DB) != base:
        raise ValueError("database changed while planning")
    return report


def create_worktree(report, path):
    if path.exists() or path.resolve().is_relative_to(ROOT):
        raise ValueError("choose a new worktree outside the repository")
    if git("status", "--porcelain") or git("rev-parse", "HEAD") != report["base_commit"]:
        raise ValueError("worktree is not a clean copy of the planned base")
    branch = report["branch"]
    if git("branch", "--list", "--all", branch, "*/" + branch):
        raise ValueError("target branch already exists. Inspect and continue there")
    # Never reset an existing ref or discard working files.
    git("worktree", "add", "-b", branch, str(path.resolve()), report["base_commit"])
