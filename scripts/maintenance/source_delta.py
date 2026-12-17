"""Compare two offline source trees and locate knowledge affected by upstream changes."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from contextlib import closing
from dataclasses import dataclass
import json
from pathlib import Path
import re
import sqlite3
import sys

from lxml.etree import LxmlError

if __package__:
    from . import api106
else:
    import api106


ROOT = Path(__file__).resolve().parents[2]
DATABASE = ROOT / ".agents/skills/cangjie-coding/references/knowledge.sqlite3"
# The extractor emits URLs from its original release. Compare relative paths,
# never mistake a new release number in a URL for an API change.
LAYOUT = (
    (r"https://cj-docs\.gitcode\.com/zh/[^/]+/(.+)", "docs/"),
    (r"https://raw\.gitcode\.com/Cangjie/cangjie_stdx/raw/[^/]+/doc/libs_stdx/(.+)", "extension/docs/"),
    (r"https://raw\.gitcode\.com/Cangjie/cangjie_runtime/raw/[^/]+/std/libs/std/process/(process\.cj)", ""),
)


def source_path(url: str) -> str:
    for pattern, prefix in LAYOUT:
        if match := re.fullmatch(pattern, url):
            return prefix + match[1]
    raise ValueError(f"Unknown source layout: {url}")


def inventory(root: Path) -> dict[str, str]:
    files = {}
    for name, suffix in (("docs", ".html"), ("extension/docs", ".md")):
        directory = root / name
        if not directory.is_dir() or directory.is_symlink() or directory.parent.is_symlink():
            raise ValueError(f"Expected a local source directory: {directory}")
        for path in sorted(directory.rglob("*")):
            if path.is_symlink():
                raise ValueError(f"Source symlinks are not supported: {path}")
            if path.is_file() and path.suffix == suffix:
                files[path.relative_to(root).as_posix()] = api106.sha(path.read_bytes())
    process = root / "process.cj"
    if process.is_symlink():
        raise ValueError("process.cj must not be a symlink")
    if process.is_file():
        files["process.cj"] = api106.sha(process.read_bytes())
    if not files:
        raise ValueError("Empty source snapshot")
    return files


def baseline(db_path: Path, files: dict[str, str]) -> tuple[dict, dict]:
    pages, sections = defaultdict(set), defaultdict(set)
    with closing(sqlite3.connect(db_path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        expected = {}
        for url, digest in db.execute("SELECT url,sha256 FROM sources"):
            key = source_path(url)
            if key in expected:
                raise ValueError(f"Ambiguous source path in database: {key}")
            expected[key] = digest
        mismatch = sorted(k for k in files.keys() | expected.keys() if files.get(k) != expected.get(k))
        if mismatch:
            raise ValueError(
                f"Baseline differs from database for {len(mismatch)} files, first: {mismatch[0]}"
            )
        for doc, url, anchor in db.execute("SELECT doc_id,url,anchor FROM evidence"):
            path = source_path(url)
            pages[path].add(doc)
            sections[path, anchor].add(doc)
    return pages, sections


def label(value: str) -> str:
    return re.sub(r"\s*\(deprecated\)\s*$", "", value, flags=re.I).strip()


@dataclass(frozen=True)
class Section:
    path: str
    anchor: str
    item: api106.Declaration

    def family(self):
        """Only compare overloads within a package, owner and exact extension."""
        d = self.item
        name = label(d.heading)
        if name.startswith(("func ", "static func ", "init(", "const init(")):
            name = name.partition("(")[0]
        return d.package, d.level, d.owner, label(d.extension), name

    def record(self):
        d = self.item
        return {
            "path": self.path, "anchor": self.anchor, "package": d.package, "owner": d.owner,
            "extension": d.extension, "heading": d.heading, "signature": d.signature,
            "deprecated": d.deprecated, "prose_sha256": api106.sha("\n".join(d.prose)),
        }


def extract(root: Path, files: dict[str, str]) -> list[Section]:
    sources, items = api106.read_sources(root / "docs", root / "extension/docs")
    for url, (digest, _, _) in sources.items():
        if files.get(source_path(url)) != digest:
            raise ValueError(f"Source changed during extraction: {source_path(url)}")
    counts = Counter()
    result = []
    for item in items:
        # Match api106.apply's occurrence numbering for non-unique Markdown anchors.
        key = item.url, item.anchor
        occurrence = counts[key]
        counts[key] += 1
        anchor = f"{item.anchor}-{occurrence}" if occurrence else item.anchor
        result.append(Section(source_path(item.url), anchor, item))
    anchors = Counter((entry.path, entry.anchor) for entry in result)
    for key, n in anchors.items():
        if n != 1 or not key[1]:
            raise ValueError(f"Ambiguous or missing section anchor: {key}")
    api_files = {name for name in files if Path(name).parent.name.endswith("_api")}
    unparsed = sorted(api_files - {entry.path for entry in result})
    if unparsed:
        raise ValueError(f"API page without recognizable sections: {unparsed[0]}")
    return result


def align(old: list[Section], new: list[Section]):
    """Pair unchanged overloads first. Never zip two ambiguous residual lists."""
    a, b = dict(enumerate(old)), dict(enumerate(new))
    for identity in (
        lambda s: (s.family(), label(s.item.heading), s.item.signature,
                   tuple(s.item.prose), s.item.deprecated),
        lambda s: (s.family(), label(s.item.heading), s.item.signature),
        lambda s: (s.family(), label(s.item.heading)),
        lambda s: s.family(),
    ):
        left, right = defaultdict(list), defaultdict(list)
        for i, section in a.items():
            left[identity(section)].append(i)
        for j, section in b.items():
            right[identity(section)].append(j)
        for key, ids in left.items():
            if len(ids) == len(right[key]) == 1:
                yield a.pop(ids[0]), b.pop(right[key][0])
    # Identical repeated headings may have no unique semantic identity.
    # Anchor is safe for exact duplicates only.
    remaining = defaultdict(list)
    for j, section in b.items():
        remaining[section.path, section.anchor].append(j)
    for section in a.values():
        match = next((j for j in remaining[section.path, section.anchor]
                      if j in b and section == b[j]), None)
        if match is None:
            yield section, None
        else:
            yield section, b.pop(match)
    for section in b.values():
        yield None, section


def changes(before: Section | None, after: Section | None) -> list[str]:
    if before is None:
        return ["added"]
    if after is None:
        return ["removed"]
    result = []
    a, b = before.item, after.item
    if a.deprecated != b.deprecated:
        result.append("deprecated" if b.deprecated else "restored")
    if a.signature != b.signature:
        result.append("signature")
    if label(a.heading) != label(b.heading):
        result.append("heading")
    if a.prose != b.prose:
        result.append("prose")
    if (before.path, before.anchor) != (after.path, after.anchor):
        result.append("location")
    return result


def active_excerpts(sections: list[Section]) -> Counter:
    """Match import semantics, including distinct occurrences of the same heading."""
    return Counter(
        (item.url, section.anchor, api106.sha("\n".join([item.heading, item.signature, *item.prose])))
        for section in sections
        if not (item := section.item).deprecated
    )


def verify_evidence(database: Path, sections: list[Section]) -> int:
    """File checksums alone cannot detect a missing, duplicated or outdated API excerpt."""
    current = active_excerpts(sections)
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        recorded = Counter(db.execute(
            "SELECT url,anchor,excerpt_hash FROM evidence WHERE relation IN ('declaration','heading')"
        ))
    if current != recorded:
        missing, stale = current - recorded, recorded - current
        url, anchor, _ = next(iter(missing or stale))
        raise ValueError(f"API evidence mismatch: missing={sum(missing.values())}, "
                         f"stale={sum(stale.values())}, first={source_path(url)}#{anchor}")
    return sum(current.values())


def compare(old: Path, new: Path, database: Path, *, verify_api=False) -> dict:
    old_files, new_files = inventory(old), inventory(new)
    pages, sections = baseline(database, old_files)
    old_api = extract(old, old_files)
    new_api = old_api if old.resolve() == new.resolve() else extract(new, new_files)
    files, declarations = [], []
    for path in sorted(old_files.keys() | new_files.keys()):
        if old_files.get(path) == new_files.get(path):
            continue
        if path not in old_files:
            status = "added"
        elif path not in new_files:
            status = "removed"
        else:
            status = "changed"
        files.append({
            "path": path, "status": status, "before": old_files.get(path),
            "after": new_files.get(path), "review_ids": sorted(pages[path]),
        })
    for before, after in align(old_api, new_api):
        flags = changes(before, after)
        if not flags:
            continue
        declarations.append({
            "changes": flags, "before": before.record() if before else None,
            "after": after.record() if after else None,
            "review_ids": sorted(sections[before.path, before.anchor]) if before else [],
        })
    if inventory(old) != old_files or inventory(new) != new_files:
        raise ValueError("Input changed during comparison")
    targeted = {doc for row in declarations for doc in row["review_ids"]}
    review = sorted(targeted | {doc for row in files for doc in row["review_ids"]})
    summary = {
        "files": [len(old_files), len(new_files)],
        "sections": [len(old_api), len(new_api)],
        "file_changes": Counter(r["status"] for r in files),
        "changed_sections": len(declarations),
        "section_changes": Counter(k for d in declarations for k in d["changes"]),
        "direct_review_count": len(targeted),
        "review_count": len(review),
    }
    if verify_api:
        summary["verified_excerpts"] = verify_evidence(database, old_api)
    return {
        "format": 1, "summary": summary, "files": files,
        "declarations": declarations, "direct_review_ids": sorted(targeted), "review_ids": review,
        "inventories_sha256": [
            api106.sha(json.dumps(fileset, sort_keys=True, separators=(",", ":")))
            for fileset in (old_files, new_files)
        ],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("old", type=Path, help="Original cached inputs matching the database")
    parser.add_argument("new", type=Path, help="Candidate cached inputs with the same directory layout")
    parser.add_argument("--db", type=Path, default=DATABASE, help="Read-only baseline database")
    parser.add_argument("--report", type=Path, help="New JSON file outside the source trees")
    parser.add_argument("--check", action="store_true", help="Exit 1 when differences are found")
    parser.add_argument("--verify-evidence", action="store_true", help="Verify all active API excerpts in the baseline")
    args = parser.parse_args()
    try:
        if args.report:
            output = args.report.resolve()
            if output == args.db.resolve() or any(
                output.is_relative_to(p.resolve()) for p in (args.old, args.new)
            ):
                parser.error("Choose a new report outside the source trees")
        report = compare(args.old, args.new, args.db, verify_api=args.verify_evidence)
        if args.report:
            args.report.parent.mkdir(parents=True, exist_ok=True)
            with args.report.open("x", encoding="utf-8") as stream:
                json.dump(report, stream, ensure_ascii=False, indent=2, sort_keys=True)
                stream.write("\n")
        print(json.dumps(report["summary"], ensure_ascii=False, sort_keys=True))
        return int(args.check and bool(report["files"] or report["declarations"]))
    except (OSError, ValueError, sqlite3.Error, KeyError, IndexError, LxmlError) as exc:
        parser.error(f"Cannot compare sources: {exc}")


if __name__ == "__main__":
    sys.exit(main())
