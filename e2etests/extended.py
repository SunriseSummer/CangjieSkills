"""Independent acceptance for projects beyond the bounded maintenance/CLI suite."""
import os
from pathlib import Path
import re
import sys
import tempfile
import tomllib

from accept_case import require, run, source_code
import projects as p


def certificates(root, env):
    certs = root / "certs"
    certs.mkdir()
    for name, flag, output, subject in (("ca", "-x509", "ca.crt", "TestCA"), ("server", "-new", "server.csr", "127.0.0.1")):
        run(certs, "openssl", "req", flag, "-newkey", "rsa:2048", "-keyout", name + ".key", "-out", output,
            "-nodes", "-subj", "/CN=" + subject, **env)
    p.put(certs / "san", "subjectAltName=IP:127.0.0.1\nkeyUsage=digitalSignature,keyEncipherment\nextendedKeyUsage=serverAuth\n")
    run(certs, "openssl", "x509", "-req", "-in", "server.csr", "-CA", "ca.crt", "-CAkey", "ca.key",
        "-CAcreateserial", "-out", "server.crt", "-days", "30", "-extfile", "san", **env)


def workspace(root):
    manifest = tomllib.loads(p.read(root / "cjpm.toml"))
    require(set(manifest) == {"workspace"} and sorted(manifest["workspace"].get("members", [])) == sorted(p.MEMBERS),
            "expected four workspace members")
    for name, deps in p.MEMBERS.items():
        member = root / name
        data = tomllib.loads(p.read(member / "cjpm.toml"))
        package = data.get("package", {})
        require(package.get("name") == f"rule_{name}" and package.get("output-type") ==
                ("executable" if name == "app" else "static"), f"check package in {name}")
        links = data.get("dependencies", {})
        require(set(links) == {"rule_" + d for d in deps} and all(
            (member / links["rule_" + d]["path"]).resolve() == root / d for d in deps), f"check dependencies in {name}")
    facade = source_code(p.read(root / "facade/src/facade.cj"))
    for name in ("core", "builtins"):
        require(re.search(rf"\bpublic\s+import\s+rule_{name}\b", facade), f"re-export rule_{name}")


def expected(task):
    """Use the actual demonstrations in the tasks, including trailing newlines."""
    name = task.name
    if name == "event_ledger_archive":
        return None  # accept.py checks its own golden report and repeated execution.
    if name in ("reflect_mapper", "source_metrics"):
        return "Ada:true\n" if name == "reflect_mapper" else "demo:1\n"
    text = p.read(task / "task.md")
    if name == "secure_local_sync":
        return re.search(r"`{3}\n(secure_local_sync .*?)`{3}", text, re.S)[1]
    if name in ("web_framework", "json_parser", "mustache", "linq_dsl", "notebook"):
        return re.search(r"(?:期望|预期)输出\**：\s*`{3}\n(.*?)`{3}", text, re.S)[1]
    demos = [d for d in re.findall(r"`{3}text\n(.*?)`{3}", text, re.S) if not d.startswith("cjpm ")]
    return demos[-1] if demos and name != "frame_decoder_fix" else None


def mismatch(expected, actual):
    """Bound the diagnostic around the first difference, even for long JSON output."""
    offset = next((i for i, (a, b) in enumerate(zip(expected, actual)) if a != b),
                  min(len(expected), len(actual)))
    line = expected.count("\n", 0, offset) + 1
    column = offset - expected.rfind("\n", 0, offset)
    context = slice(max(0, offset - 40), offset + 120)
    return (f"check demo output at line {line}, column {column}, "
            f"expected {expected[context]!r}, got {actual[context]!r}")


def check_demo(task, output):
    demo = output.removesuffix("\ncjpm run finished\n")
    golden = expected(task)
    if task.name == "notebook":
        demo = re.sub(r"^HTTPS server started on port [1-9]\d*", "HTTPS server started on port <随机端口>", demo)
    if golden is not None:
        if demo != golden:
            raise ValueError(mismatch(golden, demo))
    elif task.name == "frame_decoder_fix":
        require(re.fullmatch(r"(?:\d+\|\d+\|\d+\n){2}buffered=0\n", demo), "show both frames and remaining buffer")
    elif task.name == "sharded_word_index":
        require(re.search(r"documents=\d+ words=\d+", demo), "show document and word counts")
    elif task.name == "command_router":
        require(len(demo.strip().splitlines()) >= 3, "show status, body and parameters on separate lines")
    elif task.name in ("kalman_filter", "shape_analytics"):
        require(demo.strip(), "missing demo output")


def check(task, project, skill, archive):
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp) / "project"
        try:
            p.restore(task, project, root, skill, archive)
            return validate(task, root, skill)
        except (KeyError, TypeError) as exc:
            raise ValueError(f"check project configuration: {exc}") from exc


def validate(task, root, skill):
    name = task.name
    spec = p.specification(task)
    count = spec["tests"]
    env = {"HOME": str(root.parent)}
    for rel in spec["editable"]:
        if rel.endswith(".cj"):
            code = source_code(p.read(root / rel))
            require(not re.search(r"@(?:Test|TestCase|TestSuite)\b", code), "tests belong only in frozen files")
    if name in p.AUDITORS:
        run(root, sys.executable, task / "accept.py", "--project", root, **env)
        return count
    if name == p.WORKSPACE:
        workspace(root)
    if name in p.STDX:
        libs, = (root.parent / ".cangjie/stdx").glob("*/dynamic/stdx")
        env["LD_LIBRARY_PATH"] = os.pathsep.join([str(libs), os.environ.get("LD_LIBRARY_PATH", "")])
    if name == "kalman_filter":
        libs = root / "libs"
        libs.mkdir()
        run(root, "cc", "-shared", "-fPIC", "c_src/kalman_filter.c", "-o", libs / "libkalman_filter.so", "-lm", **env)
        env["LD_LIBRARY_PATH"] = os.pathsep.join([str(libs), os.environ.get("LD_LIBRARY_PATH", "")])
    if name == "notebook":
        certificates(root, env)
    if name in ("event_ledger_archive", "secure_local_sync"):
        run(root, sys.executable, task / "accept.py", "--project", root, "--skill-root", skill, **env)
        if name == "event_ledger_archive":
            return count
    run(root, "cjpm", "clean", **env)
    run(root, "cjpm", "build", **env)
    results = run(root, "cjpm", "test", "--no-color", **env)
    require(re.search(rf"TOTAL:\s*{count}\s+PASSED:\s*{count},\s*SKIPPED: 0, ERROR: 0\s+FAILED: 0\b", results),
            f"expected {count} passing tests, no skips: {results[-600:]}")
    where = root / "app" if name == p.WORKSPACE else root
    check_demo(task, run(where, "cjpm", "run", **env))
    if name == "quality_gate_expression_vm":
        for _ in range(2):
            before = {f: f.read_bytes() for f in (root / "src").glob("*.cj")}
            run(root, sys.executable, "accept.py", **env)
            require(before == {f: f.read_bytes() for f in (root / "src").glob("*.cj")}, "quality.py edited src")
    return count
