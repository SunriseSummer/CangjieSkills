"""Ensure the four quarantined Linux API declarations still require review."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from contextlib import closing
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from knowledge import DEFAULT_DB, connect

KEY = "std.unittest.struct.keyoptimizemocksforbench"
# The type itself is absent. Its two properties cannot be tested independently.
PROBES = {
    "std.unittest.class.testpackage.enableoptimizedmockforbench": (
        "func configure(x: TestPackage) { x.enableOptimizedMockForBench() }",
        "sema_not_member_of",
        "enableOptimizedMockForBench",
    ),
    KEY + ".prop-name": (
        "func name(x: KeyOptimizeMocksForBench): String { x.name }",
        "sema_undeclared_type_name",
        "KeyOptimizeMocksForBench",
    ),
    KEY + ".prop-optimizemocksforbench": (
        "func option() { KeyOptimizeMocksForBench.optimizeMocksForBench }",
        "sema_undeclared_identifier",
        "KeyOptimizeMocksForBench",
    ),
    "stdx.unittest.data.class.serializableprovider.prop-isinfinite": (
        "func infinite(x: SerializableProvider<Int64>): Bool { x.isInfinite }",
        "sema_not_member_of",
        "isInfinite",
    ),
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--stdx", type=Path, required=True)
    args = parser.parse_args()
    version = subprocess.check_output(["cjc", "-v"], text=True)
    if "1.0.6 (cjnative)" not in version or "x86_64-unknown-linux-gnu" not in version:
        parser.error("these diagnostic expectations target cjc 1.0.6 on Linux x86-64")
    with closing(connect(args.db)) as db:
        inactive = {
            r[0] for r in db.execute("SELECT id FROM documents WHERE availability='quarantined'")
        }
    if inactive != set(PROBES) | {KEY}:
        sys.exit("quarantine inventory changed, review the new SDK and declaration set")

    lines = ["package checkinactive", "import std.unittest.*", "import stdx.unittest.data.*"]
    expected = {}
    for doc, (code, kind, symbol) in PROBES.items():
        lines.append(code)
        expected[len(lines)] = doc, kind, symbol
    with tempfile.TemporaryDirectory(prefix="cj-inactive-") as tmp:
        Path(tmp, "inactive.cj").write_text("\n".join(lines) + "\n", encoding="utf-8")
        result = subprocess.run(
            [
                "cjc",
                "--output-type=staticlib",
                "--diagnostic-format=json",
                "--import-path",
                str(args.stdx.resolve()),
                "inactive.cj",
            ],
            cwd=tmp,
            check=False,
            timeout=60,
            text=True,
            encoding="utf-8",
            capture_output=True,
        )
    if result.returncode != 1:
        sys.exit(f"expected compiler rejection, received {result.returncode}. Review inactive APIs")
    for diagnostic in json.loads(result.stderr)["Diags"]:
        if diagnostic["Severity"] != "error":
            continue
        line = diagnostic["Location"]["Line"]
        target = expected.pop(line, None)
        if not target or diagnostic["DiagKind"] != target[1] or target[2] not in diagnostic["Message"]:
            sys.exit(f"unexpected compiler error at line {line}: {diagnostic['Message']}")
    if expected:
        sys.exit(f"expected rejection missing, review these APIs: {list(expected.values())}")
    print(f"Confirmed {len(PROBES)} expected diagnostics for {len(inactive)} quarantined nodes")


if __name__ == "__main__":
    main()
