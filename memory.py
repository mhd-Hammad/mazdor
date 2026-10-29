"""
Mazdor memory — auto session summaries written to .mazdor/MEMORY.md on exit.
"""

from pathlib import Path
from datetime import datetime, timezone

SUMMARY_PROMPT = (
    "You are summarizing a coding session. Write ONE short sentence (max 20 words) "
    "describing what the user did or asked about. Always provide a summary. "
    "Examples: 'Created greet.py and ran it successfully.' or 'Explored project structure.'"
)


async def summarize_session(agent, message_history: list) -> str | None:
    """One LLM call to distill the session into a single sentence.

    Args:
        agent: the Pydantic AI agent instance (passed in to avoid circular import).
        message_history: the session's message history.
    """
    if len(message_history) < 2:
        return None
    try:
        from deps import AgentDeps
        deps = AgentDeps(cwd=Path(".").resolve())
        result = await agent.run(
            SUMMARY_PROMPT,
            message_history=message_history[-8:],
            deps=deps,
        )
        summary = result.output.strip()
        if not summary:
            return None
        return summary.split("\n")[0].strip() or None
    except Exception as e:
        print(f"  \u26a0\ufe0f  Memory save failed: {str(e)[:80]}")
        return None


def append_session_summary(cwd: Path, summary: str) -> None:
    """Append a dated bullet to .mazdor/MEMORY.md."""
    memory_file = cwd / ".mazdor" / "MEMORY.md"
    memory_file.parent.mkdir(parents=True, exist_ok=True)
    date_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    new_line = f"- {date_str}: {summary}"
    if memory_file.exists():
        lines = memory_file.read_text(encoding="utf-8").strip().splitlines()
    else:
        lines = ["# Session Memory", ""]
    lines.append(new_line)
    while len(lines) > 200:
        for i, line in enumerate(lines):
            if line.startswith("- "):
                lines.pop(i)
                break
        else:
            break
    memory_file.write_text("\n".join(lines) + "\n", encoding="utf-8")


# Number of memory bullets above which compression kicks in. Append-only memory
# accumulates duplicates and SUPERSEDED notes (e.g. "added X" then "reverted X"),
# both of which get injected into the prompt every session and can mislead the
# agent. Compression merges/drops those while keeping the dated-bullet format.
COMPRESS_AFTER_BULLETS = 15

COMPRESS_PROMPT = (
    "Below are dated session-memory bullets for a coding project. Rewrite them "
    "into a CLEANER list:\n"
    "- Drop notes that a later note SUPERSEDES or reverses (keep only the final truth).\n"
    "- Merge duplicates and near-duplicates into one bullet.\n"
    "- Keep the '- YYYY-MM-DD: text' format. Keep the most recent date when merging.\n"
    "- Preserve every fact that still matters; do NOT invent anything.\n"
    "- Order oldest to newest. Output ONLY the bullet lines, nothing else.\n\n"
    "Bullets:\n{bullets}"
)


async def compress_memory_file(agent, cwd: Path) -> bool:
    """Compress .mazdor/MEMORY.md: one LLM call merges duplicates and drops
    superseded notes so the injected memory stays accurate and small.

    Returns True if the file was rewritten. Safe: on any failure or if there's
    little to compress, it leaves the file untouched.
    """
    memory_file = cwd / ".mazdor" / "MEMORY.md"
    if not memory_file.exists():
        return False

    lines = memory_file.read_text(encoding="utf-8").strip().splitlines()
    bullets = [ln for ln in lines if ln.strip().startswith("- ")]
    if len(bullets) <= COMPRESS_AFTER_BULLETS:
        return False  # not worth a call yet

    try:
        from deps import AgentDeps
        result = await agent.run(
            COMPRESS_PROMPT.format(bullets="\n".join(bullets)),
            deps=AgentDeps(cwd=cwd),
        )
        new_bullets = [
            ln.strip() for ln in (result.output or "").splitlines()
            if ln.strip().startswith("- ")
        ]
    except Exception as e:
        print(f"  \u26a0\ufe0f  Memory compression failed: {str(e)[:80]}")
        return False

    if not new_bullets:
        return False  # don't wipe memory on an empty/garbled result

    header = [ln for ln in lines if not ln.strip().startswith("- ")] or ["# Session Memory", ""]
    memory_file.write_text("\n".join(header + new_bullets) + "\n", encoding="utf-8")
    return True