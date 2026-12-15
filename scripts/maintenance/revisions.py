"""Compare SQLite editions and transplant reviewed editorial changes into a new copy."""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from contextlib import closing, ExitStack
from dataclasses import dataclass
import difflib
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import knowledge

EDITABLE = ("title", "summary", "body")
LOCKED = ("kind", "package", "domain", "parent_id", "path", "signature", "signatures", "availability")
VERSION_LITERAL = re.compile(r"(?<![\d.])\d+\.\d+\.\d+(?:\.\d+)?(?![\d.])")


@dataclass
class Snapshot:
    db: sqlite3.Connection
    version: str
    stdx: str
    docs: dict
    evidence: dict

    @classmethod
    def open(cls, path, stack):
        db = stack.enter_context(closing(knowledge.connect(path, expected_version=None)))
        db.execute("BEGIN")
        knowledge.check(db)
        meta = dict(db.execute("SELECT * FROM meta"))
        if meta.get("import_stage") != "official":
            raise ValueError("incomplete import")
        docs = {r["id"]: r for r in db.execute("SELECT * FROM documents")}
        evidence = defaultdict(list)
        for doc, relation, digest in db.execute(
            "SELECT doc_id,relation,excerpt_hash FROM evidence ORDER BY doc_id,relation,excerpt_hash"
        ):
            evidence[doc].append((relation, digest))
        return cls(db, meta["cangjie_version"], meta["stdx_version"], docs, dict(evidence))


def changes(base, other, key):
    a, b = base.docs.get(key), other.docs.get(key)
    if not a or not b:
        return ["added"] if b else ["removed"]
    fields = [f for f in EDITABLE + LOCKED if a[f] != b[f]]
    if base.evidence.get(key) != other.evidence.get(key):
        fields.append("evidence")
    return fields


def describe(base, edited, target=None, selection=(), include_text=False):
    if target and (base.version, base.stdx) != (edited.version, edited.stdx):
        raise ValueError("editorial changes must be based on the same source release")
    keys = base.docs.keys() | edited.docs.keys()
    if selection:
        unknown = set(selection) - keys
        if unknown:
            raise ValueError(f"unknown IDs: {sorted(unknown)}")
        keys = set(selection)
    report, edits = [], {}
    for key in sorted(keys):
        fields = changes(base, edited, key)
        if not fields:
            continue
        row = {"id": key, "changed": fields}
        report.append(row)
        if include_text and key in base.docs and key in edited.docs:
            row["diff"] = {
                f: list(
                    difflib.unified_diff(
                        base.docs[key][f].splitlines(),
                        edited.docs[key][f].splitlines(),
                        fromfile="base",
                        tofile="edited",
                        lineterm="",
                    )
                )
                for f in fields
                if f in EDITABLE
            }
        if not target:
            continue
        upstream = changes(base, target, key)
        row["upstream"] = upstream
        protected = set(fields + upstream) - set(EDITABLE)
        if protected:
            row.update(status="conflict", reason="contract, structure or evidence changed")
            continue
        new, local = target.docs[key], edited.docs[key]
        pending = [f for f in fields if new[f] != local[f]]
        if not pending:
            row["status"] = "already_applied"
            continue
        if new["availability"] == "quarantined":
            row.update(status="conflict", reason="quarantined")
            continue
        if set(pending) & set(upstream):
            row.update(status="conflict", reason="same field changed on both sides")
            continue
        if (target.version, target.stdx) != (base.version, base.stdx):
            if not base.evidence.get(key) or any(VERSION_LITERAL.search(local[f]) for f in pending):
                row.update(status="conflict", reason="version-sensitive text or unverified provenance")
                continue
        proposed = {f: (local if f in pending else new)[f] for f in EDITABLE}
        try:
            normalized = knowledge.prepare_edit(target.db, new, **proposed, reason="预审")
            if normalized[:3] != tuple(proposed[f] for f in EDITABLE):
                raise ValueError("标题和正文不一致或包含未规范化文本，请手工校对")
        except ValueError as exc:
            row.update(status="conflict", reason=str(exc))
            continue
        row["status"] = "ready"
        edits[key] = proposed
    return report, edits


def stage(snapshot, edits, path, reason):
    """Publish with no-replace semantics. Never open any of the three inputs for writing."""
    if path.exists():
        raise FileExistsError(path)
    if not reason.strip():
        raise ValueError("provide --reason when writing a staged database")
    with tempfile.TemporaryDirectory(dir=path.parent) as folder:
        temp = Path(folder) / "staged.sqlite3"
        with closing(sqlite3.connect(temp)) as copy:
            snapshot.db.backup(copy)
        with closing(knowledge.connect(temp, writable=True, expected_version=snapshot.version)) as db:
            with db:
                db.execute("BEGIN IMMEDIATE")
                for key, proposal in edits.items():
                    row = db.execute("SELECT * FROM documents WHERE id=?", (key,)).fetchone()
                    knowledge._save_edit(db, row, **proposal, reason=reason)
                knowledge.check(db)
        os.link(temp, path)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("base", type=Path, help="unmodified baseline database")
    p.add_argument("edited", type=Path, help="edited copy of the baseline")
    p.add_argument("--target", type=Path, help="incoming edition or concurrent working copy")
    p.add_argument("--id", action="append", default=[], help="limit to an exact ID, repeatable")
    p.add_argument("--diff", action="store_true", help="include unified text differences")
    p.add_argument(
        "--output", type=Path, help="new SQLite file, only if all selected changes are clean"
    )
    p.add_argument("--reason", default="")
    args = p.parse_args()
    if args.output and not (args.target and args.reason.strip()):
        p.error("--output requires --target and --reason")
    with ExitStack() as stack:
        base, edited = (Snapshot.open(path, stack) for path in (args.base, args.edited))
        target = Snapshot.open(args.target, stack) if args.target else None
        rows, edits = describe(base, edited, target, args.id, args.diff)
        summary = Counter(row.get("status", "changed") for row in rows)
        print(
            json.dumps(
                {
                    "base": base.version,
                    "edited": edited.version,
                    "target": target.version if target else None,
                    "summary": summary,
                    "changes": rows,
                },
                indent=2,
                ensure_ascii=False,
            )
        )
        if summary["conflict"]:
            return 2
        if args.output and edits:
            stage(target, edits, args.output, args.reason)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (KeyError, OSError, sqlite3.Error, ValueError) as exc:
        sys.exit(str(exc))
