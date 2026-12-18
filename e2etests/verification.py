"""Isolate compiler concurrency from model concurrency in the Linux live benchmark."""

from contextlib import contextmanager
import json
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
            count = protocol.check(task, project, skill, archive)
            gate.require(count == protocol.specification(task)["tests"], "unexpected test count")
            result.update(kind="pass", phase="complete")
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
    with Path("checks.jsonl").open("a", encoding="utf-8") as stream:
        print(json.dumps(result), file=stream)
    if result["kind"] != "pass":
        sys.exit(1)
    print("PASS", protocol.specification(task)["tests"])
