"""Summarize completed 1.0.6 SDK runs. Keep missing coverage visible and local paths private."""

from collections import Counter
from contextlib import closing
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from knowledge import DEFAULT_DB, connect


def read(path):
    return json.loads((ROOT / path).read_text(encoding="utf-8"))


def verify(condition, message):
    if not condition:
        raise ValueError(message)


def validate_guides(language, help_data, digest):
    """Count only successful, complete suites bound to this edition."""
    verify(
        language["database_sha256"] == help_data["database_sha256"] == digest,
        "guide tests ran against a different database",
    )
    lock = ROOT / "tests/language/lock.json"
    verify(
        language["lock_sha256"] == hashlib.sha256(lock.read_bytes()).hexdigest(),
        "stale language test lock",
    )
    rules = read("tests/language/rules.json")
    expected = {}
    for name, markers in rules["run"].items():
        expected["run", name] = {doc for docs in markers.values() for doc in docs}
    for name, spec in rules["reject"].items():
        expected["reject", name] = set(spec["documents"])
    for name, docs in rules["workflows"].items():
        expected["workflow", name] = set(docs)
    rows = language["results"]
    actual = {(r["mode"], r["name"]): set(r["documents"]) for r in rows if r["status"] == "PASS"}
    verify(
        expected == actual
        and len(expected) == len(rows)
        and set(language["documents"]) == set().union(*actual.values())
        and not language["summary"]["failed"],
        "incomplete language test coverage",
    )
    checks = read("tests/language/help_contracts.json")
    pairs = Counter((cmd, r["document"]) for cmd, items in checks.items() for r in items)
    results = help_data["results"]
    verify(
        help_data["level"] == "help-only"
        and not any(r["missing"] for r in results)
        and pairs == Counter((r["command"], r["document"]) for r in results)
        and set(help_data["documents"]) == {d for _, d in pairs},
        "invalid help contracts",
    )


SETUP_DOCS = {
    "tools.stdx-setup.install-version-platform",
    "tools.stdx-setup.cache-concurrency",
    "tools.stdx-setup.options-troubleshooting",
}


def validate_setup(data, digest, archive_sha256):
    script = ROOT / "tests/skill_flow/offline_stdx.py"
    limits = script.with_name("http2_limits.cj")
    verify(data.get("database_sha256") == digest and data.get("callers") == 3
           and data.get("http2_probe_sha256") == hashlib.sha256(limits.read_bytes()).hexdigest()
           and data.get("http2_limits") == ["4294967295", "0", "8192", "32768"]
           and data.get("result") == "0123" and data.get("probe_sha256") == hashlib.sha256(script.read_bytes()).hexdigest()
           and re.fullmatch("[a-f0-9]{64}", data.get("archive_sha256", ""))
           and (archive_sha256 is None or data["archive_sha256"] == archive_sha256),
           "missing, stale or incompatible offline stdx probe")


def summarize(folder, archive_sha256=None):
    digest = hashlib.sha256(DEFAULT_DB.read_bytes()).hexdigest()
    language = read(folder / "language.json")
    help_data = read(folder / "help.json")
    types = read(folder / "types.json")
    validate_guides(language, help_data, digest)
    examples = read(folder / "examples.json")
    fragments = read(folder / "compiled-fragments.json")
    api = read(folder / "api_calls.json")
    extensions = read(folder / "extensions.json")
    tests, snippets = examples["results"], fragments["results"]
    verify(
        examples["executed"]
        and fragments["executed"]
        and all(r["status"] == "PASS" for r in tests + snippets),
        "need successful SDK runs",
    )
    verify(
        examples["environment"]["cjc"] == fragments["cjc"] and "1.0.6 (cjnative)" in fragments["cjc"],
        "unexpected compiler",
    )
    tests_by_id = {r["test_id"]: r["fingerprint"] for r in tests}
    verify(
        len(tests_by_id) == len(tests) and tests_by_id == read("tests/contracts/lock.json"),
        "failed to match test lock",
    )
    verify(
        sorted(r["test_id"] for r in snippets) == sorted(read("tests/contracts/fragments.json")),
        "incomplete fragment inventory",
    )
    verify(
        all(bool(r["assertions"]) == r["ran_assertions"] for r in snippets)
        and fragments["summary"]["ran_assertions"] == sum(bool(r["assertions"]) for r in snippets),
        "not all fragment assertions ran",
    )
    verify(fragments["cjc"] in language["compiler"], "unexpected language compiler")
    with closing(connect()) as db:
        leaves = dict(
            db.execute("""SELECT d.id,d.kind FROM documents d
            WHERE NOT EXISTS (SELECT 1 FROM documents c WHERE c.parent_id=d.id)""")
        )
        expected = {
            (doc, n): " ".join(sig.split())
            for doc, body in db.execute("SELECT id,body FROM documents WHERE kind='api-member'")
            for n, sig in enumerate(
                re.findall(r"^```cangjie role=signature\n(.*?)^```", body, re.S | re.M), 1
            )
        }
        expected_extensions = {
            doc: sig
            for doc, sig in db.execute("SELECT id,signature FROM documents WHERE kind='api-extension'")
            if doc in leaves
        }
        expected_types = {
            doc: sig
            for doc, sig in db.execute("SELECT id,signature FROM documents WHERE kind='api-type'")
            if doc in leaves
        }
        quarantine = [
            r[0]
            for r in db.execute("SELECT id FROM documents WHERE availability='quarantined' ORDER BY id")
        ]
    type_rows = types["cases"]
    verify(
        len(type_rows) == len(expected_types)
        and {r["doc"]: r["signature"] for r in type_rows} == expected_types
        and all(r["code"] and not r["skip"] and not r["error"] for r in type_rows)
        and fragments["cjc"] in types["version"],
        "incomplete type compilation",
    )
    ext_rows = extensions["cases"]
    verify(
        len(ext_rows) == len(expected_extensions)
        and {r["id"]: r["signature"] for r in ext_rows} == expected_extensions
        and all(r["package_compiled"] for r in ext_rows)
        and fragments["cjc"] in extensions["version"],
        "incomplete extension compilation",
    )
    cases = api["cases"]
    actual = {(c["doc"], c["number"]): c["signature"] for c in cases}
    verify(
        actual == expected and len(actual) == len(cases), "API report differs from current declarations"
    )
    verify(
        all(not r["error"] and bool(r["code"]) != bool(r["skip"]) for r in cases),
        "failed or unclassified API cases",
    )
    covered = {r["doc"] for r in cases if not r["skip"]}
    verify(
        {r["doc"] for r in cases if r["skip"]} == set(quarantine) & leaves.keys()
        and covered.isdisjoint(quarantine),
        "unexpected API skips or positive coverage of inactive API",
    )
    covered.update(expected_extensions)
    covered.update(expected_types)
    covered.update(language["documents"])
    setup = read(folder / "setup.json")
    validate_setup(setup, digest, archive_sha256)
    verify(SETUP_DOCS <= leaves.keys(), "setup guide disappeared")
    covered.update(SETUP_DOCS)
    covered.update(d for r in tests if r["mode"] != "syntax" for d in r["documents"])
    covered.update(r["document"] for r in snippets)
    verify(covered.isdisjoint(quarantine), "quarantined nodes must not count as usable")
    gaps = sorted(leaves.keys() - covered)
    report = {
        "database_sha256": digest,
        "type_leaves_compiled": len(type_rows),
        "guide_behaviors": language["summary"],
        "offline_setup": dict(setup, documents=sorted(SETUP_DOCS)),
        "help_contracts": help_data["summary"],
        "help_only_documents": sorted(set(help_data["documents"]) & set(gaps)),
        "environment": examples["environment"],
        "tests": dict(examples["coverage"], by_mode=Counter(r["mode"] for r in tests)),
        "fragment_compilations": fragments["summary"],
        "api_calls": api["summary"],
        "extension_leaves_compiled": len(expected_extensions),
        "leaves": {
            "total": len(leaves),
            "with_sdk_probe": len(leaves) - len(gaps),
            "without_sdk_probe_by_kind": Counter(leaves[d] for d in gaps),
        },
        "quarantined": quarantine,
        "api_skips_one_based": [[r["doc"], r["number"], r["skip"]] for r in cases if r["skip"]],
        "fragment_warnings": sorted(r["test_id"] for r in snippets if "warning:" in r["diagnostics"]),
        "leaves_without_sdk_probe": gaps,
    }
    print(report["leaves"])
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reports", type=Path, default=ROOT / "reports")
    parser.add_argument("--archive-sha256", help="cross-check the source ZIP against the install receipt")
    args = parser.parse_args()
    folder = args.reports.resolve()
    report = summarize(folder, args.archive_sha256)
    path = folder / "verification106.json"
    path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    main()
