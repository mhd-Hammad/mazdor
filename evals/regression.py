"""
Mazdor regression suite (Lesson 8).

A regression test is a task that ONCE FAILED and has since been fixed. Keeping
it here means every future eval run re-checks it, so a fixed bug can never
silently come back.

How to grow this suite:
  1. The agent fails (in evals or real use) — you see it in Opik / the scorecard.
  2. You understand why (error analysis on the trace/session log).
  3. You add the failure here as a RegressionCase: the prompt that broke it +
     a check that detects the failure + a note on what went wrong.
  4. You fix the agent. The case now passes and stays in the suite forever.

Cases are stored as DATA (regression_cases.json) so new ones can be appended
without editing code, plus any code-defined checks below for richer assertions.
"""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

CASES_FILE = Path(__file__).resolve().parent / "regression_cases.json"


@dataclass
class RegressionCase:
    name: str
    prompt: str
    # A check receives the workspace Path and returns True if the fix holds.
    check: Callable[[Path], bool]
    note: str = ""


def _contains_file(filename: str, must_include: str = "") -> Callable[[Path], bool]:
    """Build a check: file exists and (optionally) contains a substring."""
    def _check(ws: Path) -> bool:
        f = ws / filename
        if not f.exists():
            return False
        if must_include:
            return must_include.lower() in f.read_text(encoding="utf-8").lower()
        return True
    return _check


def load_regression_cases() -> list[RegressionCase]:
    """Load regression cases from regression_cases.json (data-driven cases).

    Each JSON entry: {name, prompt, note, check_file, check_contains}. The
    check is reconstructed from check_file/check_contains. Returns [] if the
    file is missing or empty.
    """
    if not CASES_FILE.exists():
        return []
    try:
        entries = json.loads(CASES_FILE.read_text(encoding="utf-8"))
    except Exception:
        return []

    cases: list[RegressionCase] = []
    for e in entries:
        cases.append(RegressionCase(
            name=e["name"],
            prompt=e["prompt"],
            check=_contains_file(e.get("check_file", ""), e.get("check_contains", "")),
            note=e.get("note", ""),
        ))
    return cases


def save_regression_case(
    name: str, prompt: str, check_file: str,
    check_contains: str = "", note: str = "",
) -> None:
    """Append a new regression case to regression_cases.json. This is how a
    captured failure becomes a permanent test (see capture_failure.py)."""
    entries = []
    if CASES_FILE.exists():
        try:
            entries = json.loads(CASES_FILE.read_text(encoding="utf-8"))
        except Exception:
            entries = []
    entries.append({
        "name": name, "prompt": prompt, "note": note,
        "check_file": check_file, "check_contains": check_contains,
    })
    CASES_FILE.write_text(json.dumps(entries, indent=2), encoding="utf-8")
