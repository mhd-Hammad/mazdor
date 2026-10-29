"""
Mazdor LSP enricher (Lesson 4) — the cheapest feedback loop.

After the agent writes or edits a .py file, we statically check it and append
any errors to the tool result. The agent sees broken code IMMEDIATELY, on the
same turn, without running it and without spending an LLM call.

This is the "diagnostics enricher" (Channel 2) from the course. It currently
uses Python's built-in py_compile (syntax errors only). The enrich_python_edit
hook is the single integration point, so swapping in a real language server
(Pyright / ty) later means changing only check_python — not the call sites.
"""

import ast
from pathlib import Path

MAX_DIAGNOSTICS = 10


def check_python(path: Path) -> list[str]:
    """Return a list of diagnostic strings for a Python file. Empty = clean.

    Uses ast.parse (same syntax check as py_compile) without writing .pyc files.
    Catches syntax errors: bad indentation, missing colons, unclosed brackets, etc.
    Does NOT catch type errors — that needs a real language server (future upgrade).
    """
    try:
        source = path.read_text(encoding="utf-8")
    except Exception:
        return []  # can't read it; nothing to report

    try:
        ast.parse(source, filename=str(path))
        return []  # compiles clean — stay silent
    except SyntaxError as e:
        line = e.lineno if e.lineno is not None else "?"
        col = e.offset if e.offset is not None else "?"
        return [f"{path.name}:{line}:{col}: SyntaxError: {e.msg}"]
    except Exception as e:  # pragma: no cover - defensive
        return [f"{path.name}: {type(e).__name__}: {e}"]


def enrich_python_edit(path: Path, tool_result: str) -> str:
    """Append a diagnostics block to a tool result after a .py write/edit.

    Silent on non-Python files and on clean files — only speaks up when there
    are errors, matching how real harnesses enrich tool output for free.
    """
    if path.suffix != ".py":
        return tool_result

    diagnostics = check_python(path)
    if not diagnostics:
        return tool_result

    shown = diagnostics[:MAX_DIAGNOSTICS]
    block = "\n".join(f"  - {d}" for d in shown)
    more = ""
    if len(diagnostics) > MAX_DIAGNOSTICS:
        more = f"\n  ...and {len(diagnostics) - MAX_DIAGNOSTICS} more"
    return (
        f"{tool_result}\n\n"
        f"⚠️ py_compile found {len(diagnostics)} issue(s) in this file:\n"
        f"{block}{more}\n"
        f"Fix these before continuing."
    )
