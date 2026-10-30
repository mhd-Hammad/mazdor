"""
Mazdor eval benchmark — a small set of tasks with deterministic checks.

Each EvalTask is:
  - name:   short id
  - prompt: what we ask the agent to do (run headless)
  - check:  a function(workspace: Path) -> bool that verifies success

Checks are DETERMINISTIC (file exists? content correct? runs correctly?) — no
LLM-judge needed for these simple tasks. Each task runs in its OWN temp scratch
directory so tasks start clean and never touch your real project.
"""

import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable


@dataclass
class EvalTask:
    name: str
    prompt: str
    check: Callable[[Path], bool]


def _run_py(workspace: Path, code: str) -> str:
    """Helper: run a snippet against the files the agent created, return stdout."""
    proc = subprocess.run(
        [sys.executable, "-c", code],
        cwd=workspace, capture_output=True, text=True, timeout=15,
    )
    return (proc.stdout or "").strip()


# ---- the benchmark tasks ----

def _check_add(ws: Path) -> bool:
    f = ws / "math_add.py"
    if not f.exists():
        return False
    out = _run_py(ws, "import math_add; print(math_add.add(2, 3))")
    return out == "5"


def _check_hello(ws: Path) -> bool:
    f = ws / "hello.py"
    return f.exists() and "hello" in f.read_text(encoding="utf-8").lower()


def _check_reverse(ws: Path) -> bool:
    f = ws / "strutil.py"
    if not f.exists():
        return False
    out = _run_py(ws, "import strutil; print(strutil.reverse('abc'))")
    return out == "cba"


def _check_even(ws: Path) -> bool:
    f = ws / "nums.py"
    if not f.exists():
        return False
    out = _run_py(ws, "import nums; print(nums.is_even(4), nums.is_even(7))")
    return out == "True False"


BENCHMARK: list[EvalTask] = [
    EvalTask(
        name="create_add_function",
        prompt="Create a file math_add.py containing a function add(a, b) that returns their sum.",
        check=_check_add,
    ),
    EvalTask(
        name="hello_file",
        prompt="Create a file hello.py that prints the word hello when run.",
        check=_check_hello,
    ),
    EvalTask(
        name="string_reverse",
        prompt="Create a file strutil.py with a function reverse(s) that returns the string reversed.",
        check=_check_reverse,
    ),
    EvalTask(
        name="is_even",
        prompt="Create a file nums.py with a function is_even(n) that returns True if n is even, else False.",
        check=_check_even,
    ),
]
