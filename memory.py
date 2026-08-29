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