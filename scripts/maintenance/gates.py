"""Local acceptance gates and reproducible standalone Skill packaging."""

from __future__ import annotations

import hashlib
import importlib.metadata
import json
import os
import platform
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import zipfile
from collections import Counter
from contextlib import closing
from pathlib import Path

import edition
import knowledge

from .upgrade import ALL_CORPORA, CORPORA, EXTRAS, LABELS, ROOT, digest, git, read

REPORTS = ROOT / "reports"
REFERENCES = ROOT / "docs/data/v3"
SDK_REFERENCE = ROOT / "docs/evaluations/sdk106.json"
SOURCE_LOCK = ROOT / "scripts/maintenance/sources106.json"


def write(path, data):
    """Do not leave truncated state after an interrupted run."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode="w", encoding="utf-8") as f:
        temp = Path(f.name)
        json.dump(data, f, ensure_ascii=False, indent=2, sort_keys=True)
        f.write("\n")
    try:
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def tool(name):
    path = shutil.which(name)
    if not path:
        return None
    check = subprocess.run([path, "-v"], text=True, capture_output=True, timeout=15)
    banner = (check.stdout or check.stderr).strip()
    return {
        "path": path,
        "banner": banner,
        "compatible": check.returncode == 0 and edition.matches_toolchain(banner),
    }


def audit():
    with closing(knowledge.connect()) as db:
        db.execute("BEGIN")
        meta = dict(db.execute("SELECT * FROM meta"))
        if meta.get("stdx_version") != edition.STDX or meta.get("import_stage") != "official":
            raise ValueError("release does not match the database or import is incomplete")
        sources = dict(db.execute("SELECT url,sha256 FROM sources"))
        if not sources or read(SOURCE_LOCK) != sources:
            raise ValueError("official source lock differs from the SQLite inventory")
        counts = dict(db.execute("SELECT domain,count(*) FROM documents GROUP BY domain"))
        if sum(counts.values()) != int(meta["document_count"]):
            raise ValueError("document_count differs from the live catalog")
        examples = {r[0] for r in db.execute("SELECT path FROM documents WHERE kind='example-leaf'")}
        workflow = read(LABELS / "workflows106.json")
        if Counter(p for row in workflow for p in row["relevant"]) != Counter(examples):
            raise ValueError("each application example needs one workflow question")
        for rel in ("SKILL", "README.md"):
            text = (ROOT / rel).read_text(encoding="utf-8")
            if edition.CANGJIE not in text or edition.STDX not in text:
                raise ValueError(f"edition not declared in {rel}")
    return {
        "cangjie": edition.CANGJIE,
        "stdx": edition.STDX,
        "database": digest(knowledge.DEFAULT_DB),
        "domains": counts,
        "sources": len(sources),
        "questions": {s: len(read(LABELS / (s + ".json"))) for s in ALL_CORPORA},
    }


def doctor():
    details = audit()
    details["tools"] = {name: tool(name) for name in ("cjc", "cjpm")}
    details["python"] = platform.python_version()
    details["sqlite"] = sqlite3.sqlite_version
    details["reference_sdk_gaps"] = read(SDK_REFERENCE)["leaves"]["without_sdk_probe_by_kind"]
    details["runtime_synced"] = (
        subprocess.run(
            [sys.executable, "build.py", "--check"], cwd=ROOT, capture_output=True
        ).returncode
        == 0
    )
    details["release_inputs"] = {
        name: bool(os.getenv(name) and Path(os.environ[name]).exists())
        for name in ("STDX", "STDX_ZIP", "CHROMIUM", "CJ_SOURCES")
    }
    return details


def failures(labels, report, name):
    for row, (label, item) in enumerate(zip(labels, report["details"], strict=True), 1):
        if item["row"] != row or item["negative"] != (not label["relevant"]):
            raise ValueError(f"{name} row {row}: incompatible labels")
        if item["rank"] == 1 or (item["negative"] and not item["paths"]):
            continue
        kind = "false_positive" if item["negative"] else "ranking" if item["rank"] else "miss"
        yield {
            "corpus": name,
            "row": row,
            "issue": kind,
            **label,
            "rank": item["rank"],
            "returned": item["paths"],
        }


def triage(folder, suffix=""):
    cases = []
    # The original v3 archive predates the independent evaluation sets.
    names = CORPORA if folder == REFERENCES else (*CORPORA, *EXTRAS)
    for name in names:
        path = LABELS / f"{name}.json"
        data = read(folder / f"{name}{suffix}.json")
        if data["sha256"][path.relative_to(ROOT).as_posix()] != digest(path):
            raise ValueError(f"{name}: stale report, run the checks again")
        cases.extend(failures(read(path), data["variants"]["python_hybrid"], name))
    cases.sort(key=lambda c: (c["rank"] is not None, c["corpus"], c["row"]))
    return {"counts": dict(Counter(c["issue"] for c in cases)), "queries": cases}


def compare_coverage(report, previous):
    """Do not silently trade an existing SDK assertion for a different one."""
    if report["database_sha256"] != digest(knowledge.DEFAULT_DB):
        raise ValueError("SDK report belongs to a different database")
    for key in ("leaves_without_sdk_probe", "fragment_warnings", "quarantined"):
        extra = sorted(set(report[key]) - set(previous[key]))
        if extra:
            raise ValueError(f"new {key}: {extra[:10]}")
    if report["leaves"]["with_sdk_probe"] < previous["leaves"]["with_sdk_probe"]:
        raise ValueError("fewer leaf documents have SDK probes")


def skill_files():
    skill = knowledge.SKILL
    return sorted(
        [
            skill / "SKILL.md",
            skill / "NOTICE.md",
            knowledge.DEFAULT_DB,
            *(skill / "scripts").rglob("*.py"),
        ]
    )


def package():
    folder = ROOT / "dist"
    folder.mkdir(exist_ok=True)
    name = f"cangjie-coding-{edition.CANGJIE}.zip"
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        archive = Path(tmp) / name
        with zipfile.ZipFile(archive, "w") as z:
            for path in skill_files():
                if path.is_symlink() or not path.resolve().is_relative_to(knowledge.SKILL):
                    raise ValueError("unexpected link in Skill distribution")
                info = zipfile.ZipInfo(path.relative_to(knowledge.SKILL.parent).as_posix())
                info.create_system = 3
                info.external_attr = 0o100644 << 16
                z.writestr(info, path.read_bytes(), compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
        with zipfile.ZipFile(archive) as z:
            z.extractall(tmp)
        proc = subprocess.run(
            [
                sys.executable,
                "-I",
                "-B",
                "cangjie-coding/scripts/search_docs.py",
                "--query",
                "ArrayList.add",
                "--json",
            ],
            cwd=tmp,
            capture_output=True,
            check=True,
            timeout=60,
        )
        matches = json.loads(proc.stdout)
        if not matches or matches[0]["id"] != "std.collection.class.arraylist.add":
            raise ValueError("extracted Skill failed its isolated query")
        archive.replace(folder / name)
    return {
        "file": "dist/" + name,
        "sha256": digest(folder / name),
        "bytes": (folder / name).stat().st_size,
    }


def fingerprint(paths):
    entries = []
    for path in sorted(set(paths)):
        if path.is_symlink():
            raise ValueError(f"refuse symlink as a gate input: {path}")
        if path.is_file():
            name = path.relative_to(ROOT) if path.is_relative_to(ROOT) else path
            entries.append((name.as_posix(), digest(path)))
    return hashlib.sha256(json.dumps(entries).encode()).hexdigest()


def source_tree():
    """Includes untracked source changes. Reports, build output and prose are not test inputs."""
    paths = git("ls-files", "-z", "--cached", "--others", "--exclude-standard").split("\0")
    return fingerprint(
        ROOT / p
        for p in paths
        if p
        and (
            p.startswith(
                (".agents/", "scripts/", "web/", "tests/", "native/", "e2etests/", "docs/data/")
            )
            or p in {"SKILL", "NOTICE.md", "README.md"}
            or p.endswith(".py")
        )
    )


def compare_stdx(directory, archive):
    """The examples use a ZIP and the compiler probes use a directory. Bind the two."""
    local = {p.name: p for p in directory.glob("*") if p.suffix in {".cjo", ".so", ".bc"}}
    if "stdx.encoding.json.cjo" not in local:
        raise ValueError("stdx module files are missing")
    with zipfile.ZipFile(archive) as z:
        seen = set()
        for entry in z.infolist():
            path = Path(entry.filename)
            if path.parts[-3:-1] != ("dynamic", "stdx") or path.suffix not in {".cjo", ".so", ".bc"}:
                continue
            if path.name in seen or path.name not in local:
                raise ValueError(f"unexpected or duplicate stdx entry: {path}")
            seen.add(path.name)
            file = local[path.name]
            if entry.file_size != file.stat().st_size or z.read(entry) != file.read_bytes():
                raise ValueError(f"mismatched stdx content: {path.name}")
        if local.keys() != seen:
            raise ValueError("archive does not contain the same stdx modules as the import directory")


def release_inputs(args):
    for key in ("stdx", "archive", "chromium", "sources"):
        value = getattr(args, key)
        if not value or not Path(value).exists():
            raise ValueError(f"release input missing: --{key}")
        setattr(args, key, Path(value).resolve())
    if not (args.stdx / "stdx.encoding.json.cjo").is_file() or not args.archive.is_file():
        raise ValueError("invalid stdx directory or ZIP")
    compare_stdx(args.stdx, args.archive)
    tools = [tool(name) for name in ("cjc", "cjpm")]
    if not all(t and t["compatible"] for t in tools):
        raise ValueError(f"activate the {edition.CANGJIE} SDK before release")
    from .source_delta import inventory

    originals = inventory(args.sources)
    sdk = Path(tools[0]["path"]).resolve().parents[1]
    if not (sdk / "modules").is_dir():
        raise ValueError("expected an unpacked SDK with modules/ next to bin/")
    binaries = [args.chromium, args.archive, *(Path(t["path"]).resolve() for t in tools)]
    for base in (args.stdx, sdk / "modules", sdk / "lib", sdk / "runtime", sdk / "bin", sdk / "tools"):
        binaries.extend(p.resolve() for p in base.rglob("*") if p.is_file())
    return {
        "assets": fingerprint(binaries),
        "tools": tools,
        "sources": hashlib.sha256(json.dumps(originals, sort_keys=True).encode()).hexdigest(),
        "dependencies": {
            n: importlib.metadata.version(n)
            for n in ("lxml", "playwright", "tree-sitter", "tree-sitter-cangjie", "beautifulsoup4")
        },
    }


def snapshot(args):
    data = {
        "version": edition.CANGJIE,
        "tree": source_tree(),
        "python": sys.version,
        "sqlite": sqlite3.sqlite_version,
        "system": platform.platform(),
        "command": args.command,
    }
    if args.command == "release":
        data.update(release_inputs(args))
    return data


def stages(args):
    yield (
        "regression",
        ["verify.py", "--symbols", "--paired"],
        "Inspect the failing assertion or query row",
    )
    yield "catalog", ["scripts/evaluation/sweep.py", "--check"], "Inspect a row with sweep.py --row N"
    if args.command == "release":
        yield (
            "sources",
            ["scripts/maintenance/source_delta.py", args.sources, args.sources, "--check", "--verify-evidence"],
            "Restore the pinned official sources",
        )
        yield (
            "browser",
            ["web/browser_smoke.py", "--chromium", args.chromium],
            "Inspect the console flow in Chromium",
        )
        yield (
            "relationships",
            ["scripts/evaluation/relationships106.py", "--check", "--stdx", args.stdx],
            "Check inherited calls, result types and optional unwrapping",
        )
        yield (
            "sdk",
            [
                "scripts/validation/verify_sdk.py",
                "--execute",
                "--stdx",
                args.stdx,
                "--stdx-archive",
                args.archive,
                "--jobs",
                str(args.jobs),
            ],
            "Inspect the SDK diagnostics and the affected knowledge IDs",
        )


def run_step(folder, name, command, hint):
    log = folder / f"{name}.log"
    print(f"Running {name} → {log.relative_to(ROOT)}", flush=True)
    start = time.monotonic()
    with log.open("w", encoding="utf-8") as stream:
        run = subprocess.run(
            [sys.executable, *command],
            cwd=ROOT,
            stdout=stream,
            stderr=subprocess.STDOUT,
            env=dict(os.environ, PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1"),
            timeout=3600,
        )
    if run.returncode:
        tail = log.read_text(encoding="utf-8", errors="replace")[-1300:]
        raise ValueError(f"{hint}\n{tail}")
    evidence = [log]
    if name == "regression":
        evidence += [REPORTS / f"{s}-check.json" for s in ALL_CORPORA]
        evidence += [REPORTS / "paired106.json", REPORTS / "paired-challenge106.json"]
    if name == "catalog":
        evidence.append(REPORTS / "sweep106.json")
    if name == "sdk":
        last = log.read_text(encoding="utf-8").strip().splitlines()[-1]
        if not last.startswith("Verified: "):
            raise ValueError("missing SDK summary")
        path = Path(last.removeprefix("Verified: ")).resolve()
        if not path.is_relative_to(REPORTS):
            raise ValueError("unexpected SDK summary location")
        compare_coverage(read(path), read(SDK_REFERENCE))
        evidence.append(path)
    return {
        "seconds": round(time.monotonic() - start, 2),
        "files": {p.relative_to(ROOT).as_posix(): digest(p) for p in evidence},
    }


def reusable(previous, inputs, name):
    if previous.get("inputs") != inputs:
        return False
    files = previous.get("passed", {}).get(name, {}).get("files", {})
    return bool(files) and all(
        (ROOT / p).is_file() and digest(ROOT / p) == sha for p, sha in files.items()
    )


def run(args):
    reports = REPORTS / "harness"
    reports.mkdir(parents=True, exist_ok=True)
    path = reports / (args.command + ".json")
    previous = read(path) if args.resume and path.is_file() else {}
    folder = Path(tempfile.mkdtemp(dir=reports, prefix=args.command + "-"))
    state = {"state": "running", "stage": "preflight", "passed": {}, "run": folder.name}
    write(path, state)
    try:
        state["audit"] = audit()
        inputs = state["inputs"] = snapshot(args)
        for name, command, hint in stages(args):
            state.update(stage=name, command=[str(x) for x in command], hint=hint)
            write(path, state)
            if reusable(previous, inputs, name):
                print(f"Reusing verified evidence for {name}", flush=True)
                item = previous["passed"][name]
            else:
                item = run_step(folder, name, command, hint)
            state["passed"][name] = item
            write(path, state)
        state.update(stage="finalize", command=[], hint="Repeat on a stable snapshot")
        if snapshot(args) != inputs:
            raise ValueError("inputs changed during acceptance")
        issues = triage(REPORTS, "-check")
        write(folder / "triage.json", issues)
        state["open_queries"] = issues["counts"]
        if args.command == "release":
            state["artifact"] = package()
            if inputs["tree"] != source_tree():
                raise ValueError("project changed while packaging. Discard the archive")
        state.update(state="passed", stage="done", hint=None)
        print(
            json.dumps(
                {"report": str(path), "cases": issues["counts"], "artifact": state.get("artifact")}
            )
        )
    except BaseException as exc:
        state.update(state="failed", error=str(exc)[-1600:])
        raise
    finally:
        write(path, state)
