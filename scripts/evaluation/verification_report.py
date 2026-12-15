"""Summarize completed 1.0.6 SDK runs. Keep missing coverage visible and local paths private."""
from collections import Counter
from contextlib import closing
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


def main():
    examples = read("reports/examples.json")
    fragments = read("reports/compiled-fragments.json")
    api = read("reports/api_calls.json")
    extensions = read("reports/extensions.json")
    tests, snippets = examples["results"], fragments["results"]
    verify(examples["executed"] and fragments["executed"] and all(
        r["status"] == "PASS" for r in tests + snippets), "need successful SDK runs")
    verify(examples["environment"]["cjc"] == fragments["cjc"] and
           "1.0.6 (cjnative)" in fragments["cjc"], "unexpected compiler")
    tests_by_id = {r["test_id"]: r["fingerprint"] for r in tests}
    verify(len(tests_by_id) == len(tests) and tests_by_id == read("tests/contracts/lock.json"),
           "failed to match test lock")
    verify(sorted(r["test_id"] for r in snippets) == sorted(read("tests/contracts/fragments.json")),
           "incomplete fragment inventory")
    with closing(connect()) as db:
        leaves = dict(db.execute("""SELECT d.id,d.kind FROM documents d
            WHERE NOT EXISTS (SELECT 1 FROM documents c WHERE c.parent_id=d.id)"""))
        expected = {(doc, n): " ".join(sig.split())
                    for doc, body in db.execute("SELECT id,body FROM documents WHERE kind='api-member'")
                    for n, sig in enumerate(re.findall(r"^```cangjie role=signature\n(.*?)^```", body, re.S|re.M), 1)}
        expected_extensions = {doc: sig for doc, sig in db.execute(
            "SELECT id,signature FROM documents WHERE kind='api-extension'") if doc in leaves}
        quarantine = [r[0] for r in db.execute(
            "SELECT id FROM documents WHERE availability='quarantined' ORDER BY id")]
    ext_rows = extensions["cases"]
    verify(len(ext_rows) == len(expected_extensions)
           and {r["id"]: r["signature"] for r in ext_rows} == expected_extensions
           and all(r["package_compiled"] for r in ext_rows)
           and fragments["cjc"] in extensions["version"], "incomplete extension compilation")
    cases = api["cases"]
    actual = {(c["doc"], c["number"]): c["signature"] for c in cases}
    verify(actual == expected and len(actual) == len(cases), "API report differs from current declarations")
    verify(all(not r["error"] and bool(r["code"]) != bool(r["skip"]) for r in cases),
           "failed or unclassified API cases")
    covered = {r["doc"] for r in cases if not r["skip"]}
    covered.update(expected_extensions)
    covered.update(d for r in tests if r["mode"] != "syntax" for d in r["documents"])
    covered.update(r["document"] for r in snippets)
    gaps = sorted(leaves.keys() - covered)
    report = {
        "database_sha256": hashlib.sha256(DEFAULT_DB.read_bytes()).hexdigest(),
        "environment": examples["environment"],
        "tests": dict(examples["coverage"], by_mode=Counter(r["mode"] for r in tests)),
        "fragment_compilations": fragments["summary"],
        "api_calls": api["summary"],
        "extension_leaves_compiled": len(expected_extensions),
        "leaves": {"total": len(leaves), "with_sdk_probe": len(leaves)-len(gaps),
                   "without_sdk_probe_by_kind": Counter(leaves[d] for d in gaps)},
        "quarantined": quarantine,
        "api_skips_one_based": [[r["doc"], r["number"], r["skip"]] for r in cases if r["skip"]],
        "fragment_warnings": sorted(r["test_id"] for r in snippets if "warning:" in r["diagnostics"]),
        "leaves_without_sdk_probe": gaps,
    }
    print(report["leaves"])
    path = ROOT / "reports/verification106.json"
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
