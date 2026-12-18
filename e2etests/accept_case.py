"""Replay one bounded maintenance task in a fresh build tree (trusted code only)."""

import argparse
import csv
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import tomllib
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parent
DEFAULT_SKILL = ROOT.parent / ".agents/skills/cangjie-coding"
ANSI = re.compile(r"\x1b(?:\[[0-9;?]*[a-zA-Z]|[78])")
WARNING = re.compile(r"(?im)^\s*warning\s*:")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def phase(command):
    name = Path(command[0]).name
    action = str(command[1]) if len(command) > 1 else ""
    if name == "cjpm" and action in ("init", "clean", "build", "test", "run", "bench"):
        return f"cjpm {action}"
    if name.startswith("python") and Path(action).name in ("accept.py", "setup_stdx.py"):
        return Path(action).name
    return name if name in ("cjdb", "cjfmt", "cc", "openssl") else "command"


class CommandFailure(ValueError):
    def __init__(self, args, code, output):
        self.phase = phase(args)
        self.returncode = code
        # Classify the full log before bounding what is shown to the agent.
        self.warned = bool(WARNING.search(output))
        self.failed_tests = bool(re.search(r"(?m)^\s*(?:\[\s*FAILED\s*\]\s*CASE:|FAILED:\s*[1-9]\d*\b)", output))
        # A seeded API addition can fail while compiling frozen tests, before any case runs.
        self.audit_test_failed = (
            "cjpm build success" in output and output.rstrip().endswith("ACCEPT ERROR: cjpm test failed with exit code 1")
            and (self.failed_tests or ("error:" in output and "_test.cj:" in output))
        )
        super().__init__(f"{' '.join(map(str, args[:2]))} failed ({code})\n{diagnostic(output)}")


def diagnostic(output):
    """Retain the actual assertion before cjpm repeats the case name in a summary."""
    if len(output) <= 2500:
        return output
    issue = re.search(r"(?im)^[ \t]*(?:\[\s*(?:FAILED|ERROR)\s*\]\s*CASE:|(?:error|warning):)", output)
    start = min(max(0, issue.start() - 100), len(output) - 2500) if issue else 0
    return output[start:start + 1895] + "\n...\n" + output[-600:]


def run(root, *args, **env):
    # The model credential must never be passed to student code or cjpm.
    inherited = {k: v for k, v in os.environ.items() if k in {
        "PATH", "HOME", "LANG", "LD_LIBRARY_PATH", "CANGJIE_HOME", "CANGJIE_PATH",
        "USER", "TMPDIR", "SystemRoot", "TEMP", "TMP", "DYLD_LIBRARY_PATH"
    }}
    # A timed-out accept.py may still have cjpm and test children using the tree.
    grouped = os.name == "posix"
    with subprocess.Popen(args, cwd=root, text=True, stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          env={**inherited, **env}, start_new_session=grouped) as result:
        try:
            output, _ = result.communicate(timeout=120)
        except BaseException:  # Also clean up on a cancelled shell or interrupt, then propagate.
            if grouped:
                try:
                    os.killpg(result.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            else:
                result.kill()
            result.wait()
            raise
    out = ANSI.sub("", output)
    if result.returncode or WARNING.search(out):
        raise CommandFailure(args, result.returncode, out)
    return out


def prepare(task, dest, skill, archive):
    shutil.copytree(task / "seed", dest)
    test = task / f"{task.name}_test.cj"
    package = dest / "app" if task.name == "cjpm_workspace_fix" else dest
    shutil.copyfile(test, package / "src" / test.name)
    if task.name == "query_multimap":
        require(archive and archive.is_file(), "set STDX_ZIP to the local stdx 1.0.6.1 archive")
        run(dest, sys.executable, skill / "scripts/setup_stdx.py", "--offline", "--archive",
            archive.resolve(), "--project", dest, "--destination", dest.parent / "stdx")


def debug(root):
    # Never execute arbitrary command files provided by the candidate.
    lines = (root / "debug.cjdb").read_text(encoding="utf-8").strip().splitlines()
    require(len(lines) == 3 and lines[0] in {"image lookup -n windowEnd", "target modules lookup -n windowEnd"}
            and lines[2] == "breakpoint list", "use image lookup -n windowEnd, source break, breakpoint list")
    match = re.fullmatch(r"breakpoint set -f solution\.cj -l ([1-9]\d*)", lines[1])
    require(match, "use breakpoint set -f solution.cj -l N")
    run(root, "cjpm", "build", "-g")
    exe = root / "target/debug/bin/main"
    out = run(root, "cjdb", "--no-lldbinit", "-b", "-o", lines[0], "-o", lines[1], "-o", lines[2], exe)
    require(re.search(r"Breakpoint \d+:.*windowEnd.*solution\.cj:" + match[1] + r"[:\s]", out)
            and "locations = 1" in out, "no matching location inside windowEnd")
    require(run(root, str(exe)).strip() == "10", "wrong debug demo output")


def benchmark(root):
    code = (root / "src/hot_test.cj").read_text(encoding="utf-8")
    require(re.search(r'sink\s*=\s*render\(\s*rows\s*,\s*"\|"\s*\)', code)
            and re.search(r'Array<String>\(512,\s*repeat:\s*"sample"\)', code),
            "keep the 512-row input and assign the measured call to sink")
    run(root, "cjpm", "bench", "--no-color", "--report-format", "csv", "--report-path", "samples")
    rows = []
    for path in (root / "samples/benchmarks").glob("*.csv"):
        with path.open(encoding="utf-8", newline="") as f:
            rows.extend(csv.DictReader(f))
    require(any(r["Case"] == "renderBatch" and float(r["Median"]) > 0 and r["Unit"]
                for r in rows), "missing renderBatch measurement")


def manifest(root):
    return tomllib.loads((root / "cjpm.toml").read_text(encoding="utf-8"))


def allowed_config(task, root):
    """Reject unrelated manifest changes before invoking any build tool."""
    if task.name == "cjpm_profile_fix":
        actual = manifest(root)
        require(set(actual) == {"package", "profile"} and actual["package"] == manifest(task / "seed")["package"],
                "preserve the package and keep dependencies empty")
        settings = table(actual["profile"], "profile")
        test = table(settings.get("test"), "profile.test")
        env = table(test.get("env"), "profile.test.env")
        require(set(actual["profile"]) == {"test"} and set(test) <=
                {"random-seed", "report-path", "report-format", "env"}
                and set(env) == {"CJ_SUITE_MODE"}, "only configure the test profile")
        variable = table(env["CJ_SUITE_MODE"], "CJ_SUITE_MODE")
        require(set(variable) <= {"value", "splice-type"} and variable.get("value") == "offline"
                and variable.get("splice-type") in ("replace", "absent"), "only set the offline mode")
        require(test.get("report-path", "reports") == "reports" and test.get("report-format", "xml") == "xml",
                "write XML under reports")
    elif task.name == "cjpm_workspace_fix":
        actual = manifest(root)
        app = manifest(root / "app")
        require(set(actual) == {"workspace"} and set(table(actual["workspace"], "workspace")) <=
                {"members", "build-members", "test-members"}, "workspace member selection only")
        require(set(app) <= {"package", "dependencies", "test-dependencies"}
                and app["package"] == manifest(task / "seed/app")["package"], "preserve the application package")
        for names in actual["workspace"].values():
            require(isinstance(names, list) and all(
                    isinstance(name, str) and name in {"app", "rates", "bad_app"} for name in names),
                    "use only supplied workspace members")
        for section in ("dependencies", "test-dependencies"):
            for name, item in table(app.get(section, {}), section).items():
                require(name in {"samples", "rates"} and isinstance(item, dict)
                        and set(item) == {"path"} and isinstance(item["path"], str)
                        and item["path"] in {"../" + name, "./" + name},
                        "use local sibling modules and path only")


def profile(root):
    test = manifest(root)["profile"]["test"]
    require(test.get("report-format") == "xml" and test.get("report-path") == "reports"
            and test["random-seed"] == 17 and test["env"]["CJ_SUITE_MODE"] ==
            {"value": "offline", "splice-type": "replace"}, "check profile.test and profile.test.env")
    reports = [ElementTree.parse(x).getroot() for x in (root / "reports/tests").glob("*.xml")]
    require(sum(int(r.attrib["tests"]) for r in reports) == 3, "expected three cases in XML")
    for mode in ("host", "live"):
        env = {"CJ_SUITE_MODE": mode} if mode == "host" else {}
        require(run(root, "cjpm", "run", **env).splitlines()[0] == mode, "test env leaked into run")


def workspace(root):
    data = manifest(root)["workspace"]
    app = manifest(root / "app")
    require(data["members"] == ["rates", "app"] and data["test-members"] == ["app"]
            and data.get("build-members", data["members"]) == data["members"], "wrong member selection")
    for group, dep in [("dependencies", "rates"), ("test-dependencies", "samples")]:
        require(set(app[group]) == {dep}, f"check {group}")
        path = Path(app[group][dep]["path"])
        require(not path.is_absolute() and (root / "app" / path).resolve() == root / dep,
                f"wrong local dependency {dep}")
    run(root, "cjpm", "check")
    tree = run(root, "cjpm", "tree")
    require(all(n in tree for n in ("rates", "dispatch", "samples")), "dependency missing from tree")
    require(run(root, "cjpm", "run", "--name", "dispatch").splitlines()[0] == "21", "wrong charge")


# Keep independent declarations visible across comments. These checks supplement
# compilation and execution. They are not a Cangjie parser or a security sandbox.
_NON_CODE = re.compile(
    r'//[^\n]*|/\*.*?\*/|(?P<hash>#+)(?P<quote>["\']).*?(?P=quote)(?P=hash)|'
    r'(?P<delimiter>"{3}|\'{3}|"|\')(?:\\.|(?!(?P=delimiter)).)*(?P=delimiter)', re.S
)


def source_code(text):
    code = _NON_CODE.sub(" ", text)
    require(not re.search(r"\bfunc\s+`?(?:assertEqual|assertNotEqual|expectEqual|expectNotEqual|fail)\b", code),
            "do not replace assertion functions")
    return code


def table(value, name):
    require(isinstance(value, dict), f"{name} must be a TOML table")
    return value


def review(name, root):
    special = {"cjdb_window_fix": debug, "bench_render": benchmark,
               "cjpm_profile_fix": profile, "cjpm_workspace_fix": workspace}
    if name in special:
        special[name](root)
    if name.startswith("cjpm_"):
        return
    text = (root / "src/solution.cj").read_text(encoding="utf-8")
    code = source_code(text)
    # Structural signals supplement the behavioural assertions. They are not a proof of style.
    checks = {
        "bench_render": (r"\b(?:StringBuilder|String\.join)\b", r"\+="),
        "resource_scope_fix": (r"\btry\s*\(", r"\.close\s*\(|\bfinally\b"),
        "safe_fields": (r"\.tryParse\s*\(", r"getOrThrow|:\s*Exception\s*\)|\b(?:print|println)\s*\("),
        "retry_budget": (r"private\s+let\b", r"\b(?:DateTime|sleep)\b|\.now\s*\("),
        "query_multimap": (r"\.getAll\s*\(", r"\.split\s*\("),
        "saturating_meter": (r"\.saturatingAdd\s*\(", r"\b(?:Float\w+|catch)\b"),
    }
    if name in checks:
        need, avoid = checks[name]
        require(re.search(need, code) and not re.search(avoid, code),
                f"review the required mechanism in task.md ({need}, avoid {avoid})")


def check(task, project, skill=DEFAULT_SKILL, archive=None):
    spec = json.loads((task / "case.json").read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder) / "project"
        prepare(task, root, skill, archive)
        for part in project.rglob("*"):
            rel = part.relative_to(project)
            if "target" in rel.parts or rel.name == "cjpm.lock":
                continue
            if part.is_symlink() or (part.is_file() and not (root / rel).is_file()):
                raise ValueError(f"unexpected input {rel}")
        for original in root.rglob("*"):
            if original.is_dir():
                continue
            rel = original.relative_to(root).as_posix()
            part = project / rel
            require(part.resolve().is_relative_to(project.resolve()) and part.is_file(), f"missing {rel}")
            if rel in spec["editable"]:
                if rel.endswith(".cj"):
                    source_code(part.read_text(encoding="utf-8"))
                shutil.copyfile(part, original)
            elif task.name == "query_multimap" and rel == "cjpm.toml":
                # The generated archive location is the only per-run difference.
                candidate = part.read_text(encoding="utf-8").replace(
                    (project.parent / "stdx").as_posix(), (root.parent / "stdx").as_posix()
                )
                require(candidate == original.read_text(encoding="utf-8"), "stdx manifest changed")
            else:
                require(part.read_bytes() == original.read_bytes(), f"frozen input changed: {rel}")
        allowed_config(task, root)
        run(root, "cjpm", "clean")
        run(root, "cjpm", "build")
        text = run(root, "cjpm", "test", "--no-color", CJ_SUITE_MODE="host")
        count = spec["tests"]
        require(re.search(rf"TOTAL:\s*{count}\s+PASSED:\s*{count},\s*SKIPPED: 0, ERROR: 0\s+FAILED: 0\b",
                          text), "test count or status mismatch\n" + text[-600:])
        review(task.name, root)
        return count


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", choices=sorted(p.parent.name for p in ROOT.glob("*/case.json")))
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--prepare", type=Path)
    mode.add_argument("--check", type=Path)
    parser.add_argument("--skill", type=Path, default=DEFAULT_SKILL)
    parser.add_argument("--archive", type=Path, default=os.environ.get("STDX_ZIP"))
    args = parser.parse_args()
    task = ROOT / args.case
    if args.prepare:
        prepare(task, args.prepare.resolve(), args.skill.resolve(), args.archive)
    else:
        total = check(task, args.check.resolve(), args.skill.resolve(), args.archive)
        print(f"PASS {task.name}: {total} tests + review")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, TypeError, OSError, subprocess.TimeoutExpired) as e:
        sys.exit(str(e))
