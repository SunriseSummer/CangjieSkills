"""Reproduce the Linux SDK acceptance run in a new report directory."""

from __future__ import annotations

import argparse
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import edition

DATABASE = ROOT / ".agents/skills/cangjie-coding/references/knowledge.sqlite3"


def run(*args):
    print("+ python", *args, flush=True)
    subprocess.run(
        [sys.executable, *args],
        cwd=ROOT,
        check=True,
        env=dict(os.environ, PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1"),
    )


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--execute",
        action="store_true",
        required=True,
        help="Allow reviewed examples, native C, build scripts, local network services and macros",
    )
    parser.add_argument("--stdx", type=Path, required=True, help="dynamic/stdx import directory")
    parser.add_argument("--stdx-archive", type=Path, required=True, help="local stdx archive")
    parser.add_argument("--jobs", type=int, default=3)
    opts = parser.parse_args()
    stdx = opts.stdx.resolve()
    archive = opts.stdx_archive.resolve()
    if opts.jobs < 1 or not archive.is_file() or not (stdx / "stdx.encoding.json.cjo").is_file():
        parser.error("expected a local stdx archive, its import directory and at least one worker")
    jobs = str(opts.jobs)
    reports = ROOT / "reports"
    reports.mkdir(exist_ok=True)
    folder = Path(tempfile.mkdtemp(dir=reports, prefix="sdk-"))
    print("Run directory:", folder, flush=True)
    original = digest(DATABASE)
    run("build.py", "--check")
    run("scripts/validation/validate_structure.py", "--json", folder / "structure.json")
    run("scripts/validation/shared_examples.py")
    run("scripts/validation/test_examples.py", "--list", "--strict")
    run("scripts/validation/check_fragments.py")
    run("tests/language/run.py", "--check")
    run("tests/language/check_help.py", "--report", folder / "help.json")
    run("-B", "e2etests/validate.py", "--sdk")
    run(
        "scripts/validation/test_examples.py",
        "--execute",
        "--strict",
        "--jobs",
        jobs,
        "--allow",
        "native-c",
        "--allow",
        "network",
        "--allow",
        "build-script",
        "--allow",
        "stdx",
        "--stdx-archive",
        archive,
        "--min-pass",
        str(edition.MIN_EXAMPLES),
        "--max-compiler-warnings",
        "0",
        "--json",
        folder / "examples.json",
    )
    run(
        "scripts/validation/check_fragments.py",
        "--execute",
        "--run-assertions",
        "--jobs",
        jobs,
        "--json",
        folder / "compiled-fragments.json",
    )
    run(
        "scripts/validation/check_api_calls.py",
        "--stdx",
        stdx,
        "--min-checked",
        str(edition.MIN_API_CALLS),
        "--report",
        folder / "api_calls.json",
    )
    run("tests/api_calls/check_quarantine.py", "--stdx", stdx)
    run("tests/api_calls/audit_probes.py", "--stdx", stdx)
    run("tests/api_types/check_types.py", "--stdx", stdx, "--report", folder / "types.json")
    run("tests/extensions/check_extensions.py", "--stdx", stdx, "--report", folder / "extensions.json")
    run("tests/language/run.py", "--jobs", jobs, "--report", folder / "language.json")
    run("scripts/maintenance/guide106.py")
    run("-I", "-B", "tests/skill_flow/run.py")
    run("-I", "-B", "tests/skill_flow/offline_stdx.py", "--archive", archive, "--report", folder / "setup.json")
    if digest(DATABASE) != original:
        sys.exit("Database changed during verification. Repeat on a stable snapshot.")
    run("scripts/evaluation/verification_report.py", "--reports", folder, "--archive-sha256", digest(archive))
    print("Verified:", folder / "verification106.json")


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as exc:
        sys.exit(str(exc))
