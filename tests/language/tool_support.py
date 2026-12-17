"""Shared subprocess and assertion helpers for isolated SDK fixtures."""
import os
from pathlib import Path
import subprocess


def execute(root: Path, *args: str, expected: int = 0, **env: str) -> str:
    result = subprocess.run(args, cwd=root, env={**os.environ, **env}, timeout=60,
                            text=True, encoding="utf-8", stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if result.returncode != expected:
        raise RuntimeError(f"{' '.join(args)} exited {result.returncode}\n{result.stdout}")
    return result.stdout


def require(condition: bool, detail: str) -> None:
    if not condition:
        raise ValueError(detail)
