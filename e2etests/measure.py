"""Opt-in live Claude Code benchmark. Use only trusted tasks in a disposable Linux environment."""

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
import os
import re
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

sys.dont_write_bytecode = True
import accept_case as gate
import accept_cli
import protocol
import diagnostics
import projects
import extended
import verification

MODEL = "deepseek-flash[1m]"
PROMPT = """完成当前目录的 task.md，先用 Read 读取它。测评方已在 project/ 完成复制和依赖配置，不存在 seed/ 目录。
任务书内的相对路径均在 project/ 下。所有输入如下，不需要列目录，也不要查看脚本本身。
{inventory}

已由系统加载 cangjie-coding 的 SKILL.md，根目录是 skill。仅以下操作已授权：
Read 读取任务、源码、清单及随题测试。Edit 仅改指定文件。不要使用其他 shell 命令。
调用 Bash 执行 python3 lookup.py --query "..." --query "..." --max-results 2 访问知识库；
它原样调用 skill/scripts/search_docs.py 并记录测评指标，支持 --node 和 --view leaves。
至少查询一次与任务有关的知识，先看摘要。{initial}。
修改后用 Bash 运行 python3 check.py。它按任务书执行格式化、构建、测试及全部专用检查，已替代其他终端命令。
修改后必须重新检查，PASS 后立即结束。最后用一句话报告。可编辑文件为 {editable}。"""

LOOKUP = """import sys
from pathlib import Path
sys.path.insert(0, str(Path('skill/scripts').resolve()))
sys.argv.extend(['--trace-file', 'trace.jsonl'])
import search_docs
raise SystemExit(search_docs.main())
"""

CHECK = """from pathlib import Path
import sys
sys.path.insert(0, {module!r})
sys.dont_write_bytecode = True
import verification
verification.agent_check({slots!r}, {name!r}, {archive})
"""


def fingerprint(root):
    h = sha256()
    for p in sorted(root.rglob("*")):
        if p.is_file() and "__pycache__" not in p.parts and not p.is_symlink():
            h.update(p.relative_to(root).as_posix().encode() + b"\0" + sha256(p.read_bytes()).digest())
    return h.hexdigest()


def lines(value):
    for line in value.splitlines():
        try:
            value = json.loads(line)
            if isinstance(value, dict):
                yield value
        except ValueError:
            continue


def metrics(stdout, folder):
    events = list(lines(stdout))
    calls = [c for e in events if e.get("type") == "assistant"
             for c in e["message"]["content"] if c["type"] == "tool_use"]
    result = next((e for e in reversed(events) if e["type"] == "result"), {})
    trace = folder / "trace.jsonl"
    records = list(lines(trace.read_text(encoding="utf-8"))) if trace.exists() else []
    # Protocol 3 only measured commands with queries. Count successful node-only
    # expansions separately so a mixed --query/--node command is never counted twice.
    # The first query batch can fail or return nothing. A later rewrite
    # cannot make it a first-batch hit. Exclude node-only expansions.
    first = next((r for r in records if r.get("queries")), {})
    first_hits = [] if first.get("error") else first.get("result_ids", [])
    complete = [r for r in records if not r.get("error") and "result_ids" in r]
    records = [r for r in complete if r.get("queries")]
    nodes = [r for r in complete if not r.get("queries") and r.get("mode") in ("leaves", "indexes")]
    usage = result.get("usage", {})
    fields = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens", "output_tokens")
    stats = {k: usage.get(k, 0) for k in fields}
    checks = [x["id"] for x in calls if x["input"].get("command") == "python3 check.py"]
    outcomes = {x["tool_use_id"]: x for e in events if e["type"] == "user"
                for x in e["message"]["content"] if isinstance(x, dict) and x.get("tool_use_id") in checks}
    failed = [k for k, x in outcomes.items() if x.get("is_error")]
    first_check = next((i for i, call in enumerate(calls) if call["id"] in checks), len(calls))
    edits = [i for i, call in enumerate(calls) if call["name"] == "Edit"]
    last = outcomes.get(checks[-1]) if checks else None
    last_check = max((i for i, c in enumerate(calls) if c["id"] in checks), default=-1)
    verified = bool(last and not last.get("is_error") and re.search(r"(?m)^PASS [1-9]\d*\s*$", str(last.get("content", "")))
                    and edits and last_check > edits[-1])
    return dict(tokens=stats, total=sum(stats.values()), turns=result.get("num_turns"),
                tools=dict(Counter(x["name"] for x in calls)), checks=len(checks), failed_checks=len(failed),
                verified_after_edit=verified,
                denials=len(result.get("permission_denials", [])), status=result.get("subtype", "no_result"),
                edits_after_check=sum(c["name"] == "Edit" for c in calls[first_check + 1:]),
                models=sorted({e["message"]["model"] for e in events if e["type"] == "assistant"}),
                searches=len(records), queries=sum(len(x["queries"]) for x in records),
                characters=sum(x.get("response_characters", 0) for x in records),
                node_calls=len(nodes), node_characters=sum(x["response_characters"] for x in nodes),
                first_hits=first_hits,
                hits=sorted({i for r in records for i in r.get("result_ids", [])}))


def reproduce(args, name):
    """Freeze a short initial diagnostic before incurring model cost. Never send logs or paths."""
    task = gate.ROOT / name
    with tempfile.TemporaryDirectory() as temp:
        project = Path(temp) / "project"
        protocol.prepare(task, project, args.skill, args.archive)
        if name in projects.NAMES and not (task / "seed").exists():
            return "这是待实现的新工程，已为各源文件预建可编辑的占位内容"
        try:
            protocol.check(task, project, args.skill, args.archive)
        except gate.CommandFailure as exc:
            if (name in projects.AUDITORS and exc.phase == "accept.py"
                    and exc.returncode == 1 and exc.audit_test_failed):
                return "种子工程未通过冻结测试"
            if exc.phase not in ("cjpm build", "cjpm test") or exc.returncode < 0:
                raise
            if exc.warned:
                return f"{exc.phase} 产生警告"
            if exc.phase == "cjpm test" and exc.failed_tests:
                return "cjpm test 行为测试失败"
            return f"{exc.phase} 未通过"
        except ValueError as exc:
            if str(exc).startswith("missing required import:"):
                return "缺少题目指定导入"
            if str(exc).startswith("missing required mechanism:"):
                return "缺少题目指定机制"
            raise
        raise ValueError(f"expected the initial project to fail: {name}")


# The shell waits for the queue, formatting and every stage of the check.
# Keep the existing 120 s per child and the overall limits on each session.
SHELL_WAIT_MS = 480_000


def measure(args, name, rep):
    task = gate.ROOT / name
    spec = protocol.specification(task)
    with tempfile.TemporaryDirectory() as temp:
        folder = Path(temp)
        skill, project = folder / "skill", folder / "project"
        shutil.copytree(args.skill, skill, ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copyfile(task / "task.md", folder / "task.md")
        protocol.prepare(task, project, skill, args.archive)
        (folder / "lookup.py").write_text(LOOKUP, encoding="utf-8")
        (folder / "check.py").write_text(CHECK.format(
            module=str(gate.ROOT), name=name, slots=args.slots,
            archive=f"Path({str(args.archive.resolve())!r})" if args.archive else "None"), encoding="utf-8")
        home = folder / "home"
        home.mkdir()
        env = {k: v for k, v in os.environ.items() if k.upper() in {
            "PATH", "LANG", "CANGJIE_HOME", "LD_LIBRARY_PATH", "CANGJIE_PATH", "NODE_EXTRA_CA_CERTS",
            "SSL_CERT_FILE", "HTTPS_PROXY", "HTTP_PROXY", "NO_PROXY", "NODE_USE_ENV_PROXY"}}
        env.update(HOME=str(home), ANTHROPIC_BASE_URL="https://api.deepseek.com/anthropic",
                   ANTHROPIC_AUTH_TOKEN=os.environ["DEEPSEEK_API_KEY"], ANTHROPIC_MODEL=MODEL,
                   BASH_DEFAULT_TIMEOUT_MS=str(SHELL_WAIT_MS),
                   ANTHROPIC_DEFAULT_HAIKU_MODEL="deepseek-flash", ANTHROPIC_DEFAULT_SONNET_MODEL=MODEL,
                   ANTHROPIC_DEFAULT_OPUS_MODEL=MODEL, CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1",
                   DISABLE_TELEMETRY="1", DISABLE_AUTOUPDATER="1", CLAUDE_CODE_DISABLE_AUTO_MEMORY="1",
                   PYTHONDONTWRITEBYTECODE="1", CLAUDE_CODE_DISABLE_BACKGROUND_TASKS="1")
        permissions = [f"Edit(./project/{rel})" for rel in spec["editable"]]
        inventory = sorted(str(p.relative_to(folder)) for p in project.rglob("*") if p.is_file())
        initial = args.initial[name]
        if name not in projects.NAMES or (task / "seed").exists():
            initial = "测评方已在干净副本复现初始失败，摘要为 " + initial
        if name == "notebook":
            initial += "。测评方会按题意生成本地测试证书"
        if name == "kalman_filter":
            initial += "。测评方会从 c_src 自动编译题目要求的动态库"
        turns = 40 if name in accept_cli.TESTS else 28
        if name in projects.NAMES:
            turns = 120 if len(permissions) > 3 else 60
        prompt = PROMPT.format(inventory="，".join(inventory), initial=initial,
                               editable="，".join("project/" + rel for rel in spec["editable"]))
        cmd = ["claude", "-p", prompt, "--model", MODEL, "--no-session-persistence", "--strict-mcp-config",
               "--disable-slash-commands", "--setting-sources", "", "--permission-mode", "dontAsk",
               "--append-system-prompt-file", "skill/SKILL.md", "--tools", "Read,Edit,Bash",
               "--allowedTools", "Read(./task.md)", "Read(./project/**)", *permissions,
               "Bash(python3 lookup.py *)", "Bash(python3 check.py)",
               "--max-turns", str(turns), "--output-format", "stream-json", "--verbose"]
        start = time.monotonic()
        try:
            proc = subprocess.run(cmd, cwd=folder, env=env, text=True, capture_output=True,
                                  stdin=subprocess.DEVNULL, timeout=1800 if name in projects.NAMES else 480)
            stats = metrics(proc.stdout, folder)
            stats["exit"] = proc.returncode
        except subprocess.TimeoutExpired as e:
            stats = metrics((e.stdout or b"").decode(errors="replace"), folder)
            stats["exit"] = "timeout"
        stats["seconds"] = round(time.monotonic() - start, 2)
        attempts = folder / "checks.jsonl"
        stats["self_checks"] = list(lines(attempts.read_text(encoding="utf-8"))) if attempts.exists() else []
        stats["verified_after_edit"] = bool(stats["verified_after_edit"] and stats["self_checks"]
                                             and stats["self_checks"][-1]["kind"] == "pass")
        stats["verification"] = verification.check(args.slots, task, project, skill, args.archive)
        stats["accepted"] = stats["verification"]["kind"] == "pass"
        if not stats["accepted"]:
            stats["failure"] = stats["verification"]["phase"]
        stats["usage_reported"] = bool(stats["total"])
        stats.update(task=name, repetition=rep, task_sha256=fingerprint(task),
                     target_count=len(set(spec["knowledge"])),
                     first_referenced=sorted(set(stats.pop("first_hits")) & set(spec["knowledge"])),
                     referenced=sorted(set(stats["hits"]) & set(spec["knowledge"])))
        stats["passed"] = protocol.successful(stats)
        path = args.out / f"{name}-{rep}.json"
        path.write_text(json.dumps(stats, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(name, rep, stats["passed"], stats["status"], stats["turns"], stats["total"],
              stats["searches"], stats["checks"], stats["denials"], flush=True)
        return stats["passed"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--skill", type=Path, default=gate.DEFAULT_SKILL)
    parser.add_argument("--archive", type=Path, default=os.environ.get("STDX_ZIP"))
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=1)
    parser.add_argument("--check-jobs", type=int, default=1, help="limit simultaneous compiler checks within this run")
    parser.add_argument("--repeat", type=int, default=1)
    names = sorted(p.parent.name for p in gate.ROOT.glob("*/case.json"))
    selection = parser.add_mutually_exclusive_group()
    bounded = names + sorted(accept_cli.TESTS)
    full = sorted(bounded + projects.NAMES)
    selection.add_argument("--cases", choices=full, nargs="+")
    selection.add_argument("--suite", choices=["maintenance", "cli", "bounded", "all"], default="maintenance")
    args = parser.parse_args()
    if not args.cases:
        args.cases = {"maintenance": names, "cli": sorted(accept_cli.TESTS),
                      "bounded": bounded, "all": full}[args.suite]
    if not os.getenv("DEEPSEEK_API_KEY") or min(args.jobs, args.repeat, args.check_jobs) < 1:
        parser.error("set DEEPSEEK_API_KEY and choose positive --jobs, --check-jobs and --repeat")
    if len(set(args.cases)) != len(args.cases):
        parser.error("duplicate cases: use --repeat")
    args.skill = args.skill.resolve()
    args.out.mkdir(parents=True)
    args.check_jobs = min(args.jobs, args.check_jobs)
    active = {name: fingerprint(gate.ROOT / name) for name in args.cases}
    files = [Path(__file__), *(Path(m.__file__) for m in (gate, protocol, accept_cli, projects, extended, verification, diagnostics))]
    harness = {p.name: sha256(p.read_bytes()).hexdigest() for p in files}
    with ThreadPoolExecutor(args.check_jobs) as pool:
        args.initial = dict(zip(args.cases, pool.map(lambda n: reproduce(args, n), args.cases), strict=True))
    info = {"protocol": 7, "check_jobs": args.check_jobs, "shell_wait_ms": SHELL_WAIT_MS,
            "initial": args.initial, "model": MODEL,
            "cases": active, "harness": harness,
            "stdx_zip": sha256(args.archive.read_bytes()).hexdigest() if args.archive else None,
            "cjpm": gate.run(Path.cwd(), "cjpm", "-v").strip(), "skill": fingerprint(args.skill), "prompt": sha256(PROMPT.encode()).hexdigest(),
            "claude": gate.run(Path.cwd(), "claude", "--version").strip(),
            "compiler": gate.run(Path.cwd(), "cjc", "-v").strip(), "jobs": args.jobs, "repeat": args.repeat}
    (args.out / "run.json").write_text(json.dumps(info, indent=2) + "\n", encoding="utf-8")
    cases = [(name, i + 1) for i in range(args.repeat) for name in args.cases]
    cases.sort(key=lambda pair: -len((gate.ROOT / pair[0] / "task.md").read_bytes()))
    with tempfile.TemporaryDirectory() as args.slots, ThreadPoolExecutor(args.jobs) as pool:
        for i in range(args.check_jobs):
            (Path(args.slots) / f"{i}.lock").touch()
        outcomes = list(pool.map(lambda pair: measure(args, *pair), cases))
    if ({p.name: sha256(p.read_bytes()).hexdigest() for p in files} != harness
            or fingerprint(args.skill) != info["skill"]
            or any(fingerprint(gate.ROOT / n) != h for n, h in active.items())):
        sys.exit("Skill or tasks changed during the run")
    return int(not all(outcomes))


if __name__ == "__main__":
    sys.exit(main())
