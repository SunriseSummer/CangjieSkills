"""Isolate compiler concurrency from model concurrency in the Linux live benchmark."""

from contextlib import contextmanager
from hashlib import sha256
import json
import re
import secrets
from collections import Counter
from pathlib import Path
import signal
import subprocess
import sys
import time

import accept_case as gate
import protocol


@contextmanager
def slot(directory):
    """Check processes and grader threads compete for the same per-run slots."""
    import fcntl

    files = sorted(Path(directory).glob("*.lock"))
    if not files:
        raise ValueError("missing verification slots")
    # Only the oldest admitted waiter polls the pool. New requests cannot
    # repeatedly steal its next free slot. Locks also release on process exit.
    with (Path(directory) / "queue").open("a") as queue:
        fcntl.flock(queue, fcntl.LOCK_EX)
        while True:
            for path in files:
                with path.open("rb") as handle:
                    try:
                        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    except BlockingIOError:
                        continue
                    fcntl.flock(queue, fcntl.LOCK_UN)
                    yield
                    return
            time.sleep(0.1)


def failure(exc):
    """Return only fixed labels. Never publish commands, local paths or compiler output."""
    if isinstance(exc, subprocess.TimeoutExpired):
        return "timeout", gate.phase(exc.cmd)
    if isinstance(exc, gate.CommandFailure):
        return ("warning" if exc.returncode == 0 else "exit"), exc.phase
    if isinstance(exc, OSError):
        return "os", "environment"
    for label in ("check demo output", "frozen input", "project files", "missing required"):
        if str(exc).startswith(label):
            return "validation", label
    return "validation", "contract"


def snapshot(project, editable):
    """Bind a successful check to the formatted inputs used for the build."""
    digest = sha256()
    for name in sorted(editable):
        digest.update(name.encode() + b"\0" + sha256((project / name).read_bytes()).digest())
    return digest.hexdigest()


def check(directory, task, project, skill, archive, *, agent=False):
    """Every attempt starts with a clean build. Preserve the first failure, never retry."""
    start = time.monotonic()
    with slot(directory):
        entered = time.monotonic()
        result = {}
        try:
            if agent:
                for rel in protocol.specification(task)["editable"]:
                    if rel.endswith(".cj"):
                        gate.run(project, "cjfmt", "-f", rel)
                snapshot_id = snapshot(project, protocol.specification(task)["editable"])
            count = protocol.check(task, project, skill, archive)
            gate.require(count == protocol.specification(task)["tests"], "unexpected test count")
            result.update(kind="pass", phase="complete")
            if agent:
                result["snapshot"] = snapshot_id
        except (ValueError, KeyError, TypeError, OSError, subprocess.TimeoutExpired) as exc:
            kind, phase = failure(exc)
            result.update(kind=kind, phase=phase)
            if agent:
                print(str(exc), file=sys.stderr)
        result.update(queue_ms=round((entered - start) * 1000),
                      check_ms=round((time.monotonic() - entered) * 1000))
        return result


def agent_check(directory, task_name, archive):
    # The shell may cancel a check while its compiler has its own process
    # group. Unwind gate.run and release the slot only after the child exits.
    def cancel(signum, frame):
        raise SystemExit(128 + signum)

    signal.signal(signal.SIGTERM, cancel)
    task = gate.ROOT / task_name
    result = check(directory, task, Path("project").resolve(), Path("skill").resolve(), archive, agent=True)
    result["receipt"] = secrets.token_hex(12)
    with Path("checks.jsonl").open("a", encoding="utf-8") as stream:
        print(json.dumps(result), file=stream)
    print("CHECK", result["receipt"], flush=True)
    if result["kind"] != "pass":
        sys.exit(1)
    print("PASS", protocol.specification(task)["tests"])


def reconcile(folder, editable, calls, events):
    """Match actual checks to Bash tool invocations without interpreting shell text."""
    log = folder / "checks.jsonl"
    records = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []
    receipts = [r.pop("receipt") for r in records]
    snapshots = [r.pop("snapshot", None) for r in records]
    outcomes = {x["tool_use_id"]: x for event in events if event.get("type") == "user"
                for x in event["message"]["content"] if isinstance(x, dict) and "tool_use_id" in x}
    shell = {i: outcomes.get(c["id"], {}) for i, c in enumerate(calls) if c["name"] == "Bash"}
    marks = {i: re.findall(r"(?m)^CHECK ([0-9a-f]{24})[ \t]*$", str(x.get("content", "")))
             for i, x in shell.items()}
    counts = Counter(token for found in marks.values() for token in found)
    # Retain canonical requests (including denials) even without a corresponding completion.
    checks = [i for i in shell if calls[i]["input"].get("command") == "python3 check.py"
              or any(token in receipts for token in marks[i])]
    last = checks[-1] if checks else -1
    edits = [i for i, call in enumerate(calls) if call["name"] == "Edit"]
    verified = bool(records and edits and last > edits[-1] and records[-1]["kind"] == "pass"
                    and marks[last] == [receipts[-1]] and counts[receipts[-1]] == receipts.count(receipts[-1]) == 1
                    and not shell[last].get("is_error")
                    and re.search(r"(?m)^PASS [1-9]\d*\s*$", str(shell[last].get("content", ""))))
    if verified:
        try:
            verified = snapshots[-1] == snapshot(folder / "project", editable)
        except OSError:
            verified = False
    return dict(self_checks=records, checks=len(checks), failed_checks=sum(bool(shell[i].get("is_error")) for i in checks),
                edits_after_check=sum(i > checks[0] for i in edits) if checks else 0, verified_after_edit=verified)
