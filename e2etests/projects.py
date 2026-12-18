"""Reconstruct the extra development projects solely from their frozen inputs."""
from pathlib import Path
import re
import shutil
import sys

import accept_case as gate
import accept_cli

NAMES = sorted(t.parent.name for t in gate.ROOT.glob("*/task.md")
               if t.parent.name not in accept_cli.TESTS and not (t.parent / "case.json").exists())
AUDITORS = {"auditor_repair": 59, "auditor_incremental": 76, "macro_native_source_auditor": 59}
WORKSPACE = "workspace_rule_pipeline"
MEMBERS = {"core": (), "builtins": ("core",), "facade": ("core", "builtins"), "app": ("facade",)}
SOURCES = {
    "concurrent_cache_scheduler": "scheduler", "tcp_line_store": "line_store",
    "json_parser": "json_value json_parser", "mustache": "mustache_value mustache_template",
    "linq_dsl": "", "kalman_filter": "kalman_ffi kalman_wrapper target_tracker",
    "web_framework": "container context router web_app", "notebook": "note note_service note_server",
    "secure_local_sync": "model storage server client", "event_ledger_archive": "model codec archive",
}
STDX = {"binary_frame_archive", "event_ledger_archive", "json_catalog", "notebook",
        "secure_crypto_envelope", "secure_local_sync", "streaming_json_migrator", "x509_chain_inspector"}


def read(path):
    return path.read_text(encoding="utf-8-sig")


def test_file(task):
    test, = task.glob("*_test.cj")
    return test


def layout(task):
    """Map editable files to their initial contents. No solution is used as a scaffold."""
    name = task.name
    if (task / "seed").is_dir():
        seed = task / "seed"
        files = {p.relative_to(seed).as_posix(): read(p) for p in sorted(seed.rglob("*.cj"))}
        if name == "auditor_incremental":
            files["core/src/policy/policy.cj"] = "package auditor_core.policy\n"
        return files
    if name in AUDITORS:
        files = {f"{prefix}cjpm.toml": "# cjpm\n" for prefix in ("", "core/", "macros/", "app/")}
        files.update({"macros/src/auditor_macros.cj": "macro package auditor_macros\n",
                      "app/src/main.cj": "package auditor_app\n", "core/src/auditor_core.cj": "package auditor_core\n"})
        for pkg in ("model", "syntax", "native", "scan", "rules"):
            files[f"core/src/{pkg}/{pkg}.cj"] = f"package auditor_core.{pkg}\n"
        return files
    if name == WORKSPACE:
        files = {"cjpm.toml": "# workspace\n"}
        for member in MEMBERS:
            files[f"{member}/cjpm.toml"] = "# cjpm\n"
            stem = "main" if member == "app" else member
            files[f"{member}/src/{stem}.cj"] = f"package rule_{member}\n"
        return files
    package = re.search(r"(?m)^package (\w+)", read(test_file(task)))[1]
    files = {f"src/{stem}.cj": f"package {package}\n" for stem in ["main", *SOURCES.get(name, "logic").split()]}
    if name == "linq_dsl":
        files["macros/src/query_macro.cj"] = "macro package macros\n"
    if name == "kalman_filter":
        files.update({"c_src/kalman_filter.c": "/* implementation */\n", "c_src/kalman_filter.h": "/* header */\n"})
    if name == "quality_gate_expression_vm":
        files["quality.py"] = "# quality gates\n"
    return files


def specification(task):
    count = AUDITORS.get(task.name) or len(re.findall(r"(?m)^\s*@(?:Test|TestCase)\s+func\b", read(test_file(task))))
    gate.require(count > 0, "no frozen tests")
    return {"editable": sorted(layout(task)), "tests": count, "knowledge": []}


def put(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def prepare(task, project, skill, archive):
    name = task.name
    files = layout(task)
    if (task / "seed").is_dir():
        shutil.copytree(task / "seed", project)
    elif name not in AUDITORS and name != WORKSPACE:
        project.mkdir()
        package = files["src/main.cj"].split()[1]
        gate.run(project, "cjpm", "init", "--name", package, "--type=executable")
        if name in ("linq_dsl", "kalman_filter"):
            manifests = re.findall(r"`{3}toml\n(.*?)`{3}", read(task / "task.md"), re.S)
            targets = ["cjpm.toml"] + (["macros/cjpm.toml"] if name == "linq_dsl" else [])
            for rel, manifest in zip(targets, manifests, strict=True):
                put(project / rel, manifest)
    for rel, content in files.items():
        if not (task / "seed" / rel).exists():
            put(project / rel, content)
    if name in AUDITORS:
        shutil.copytree(task / "frozen", project / "frozen")
        return
    test = test_file(task)
    src = project / ("app/src" if name == WORKSPACE else "src")
    shutil.copyfile(test, src / test.name)
    if (task / "fixtures").is_dir():
        shutil.copytree(task / "fixtures", project / "fixtures")
    if (task / "fixtures.cj").is_file():
        shutil.copyfile(task / "fixtures.cj", src / "fixtures.cj")
    if name == "quality_gate_expression_vm":
        shutil.copyfile(test, project / test.name)
        shutil.copyfile(task / "accept.py", project / "accept.py")
    if name in STDX:
        gate.require(archive and archive.is_file(), "need a local stdx archive")
        gate.run(project, sys.executable, skill / "scripts/setup_stdx.py", "--offline",
                 "--archive", archive.resolve(), "--project", project, HOME=str(project.parent))
        # These original accept.py scripts invoke setup again without --archive.
        # The installer validates its cache before considering an existing install.
        if name in ("event_ledger_archive", "secure_local_sync"):
            installation, = (project.parent / ".cangjie/stdx").glob("*/dynamic/stdx")
            cache = installation.parents[2] / ".cache"
            cache.mkdir(exist_ok=True)
            shutil.copyfile(archive, cache / (installation.parents[1].name + ".zip"))


def inputs(project):
    paths = set()
    for path in project.rglob("*"):
        gate.require(not path.is_symlink(), "project links are forbidden")
        if path.is_file():
            paths.add(path.relative_to(project).as_posix())
    return paths


def restore(task, project, clean, skill, archive):
    """Rebuild the scaffold, compare every immutable input and overlay only declared edits."""
    prepare(task, clean, skill, archive)
    paths = inputs(clean)
    gate.require(inputs(project) == paths, "unexpected or missing project files")
    editable = set(layout(task))
    for rel in sorted(paths):
        src, dst = project / rel, clean / rel
        if rel in editable:
            shutil.copyfile(src, dst)
        else:
            # setup_stdx writes the local absolute install root into the manifest.
            a, b = src.read_bytes(), dst.read_bytes()
            if task.name in STDX and rel == "cjpm.toml":
                a = a.replace(str(project.parent).encode(), str(clean.parent).encode())
            gate.require(a == b, f"frozen input changed: {rel}")
    if task.name in AUDITORS:
        shutil.rmtree(clean / "frozen")  # accept.py reinstalls the originals at their target paths.
