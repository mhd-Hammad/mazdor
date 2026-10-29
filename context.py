"""
Mazdor context management — token estimation, truncation, and microcompaction.
Only touches the in-memory message list. The JSONL log keeps full content.
"""

import dataclasses
from pydantic_ai.messages import (
    ModelMessage, ModelRequest, ModelResponse,
    ToolReturnPart, RetryPromptPart, UserPromptPart, TextPart,
)
from config import MAX_TOOL_OUTPUT_CHARS

MICRO_PLACEHOLDER = "[tool output elided by microcompaction]"

# Full-compaction summary prompt. One LLM call distills the OLD part of the
# conversation into this 6-part recap, which then replaces those old messages.
COMPACT_SUMMARY_PROMPT = (
    "Summarize the conversation so far into a compact handoff so you can keep "
    "working with the early messages dropped. Use exactly these sections, each "
    "one or two lines:\n"
    "GOAL: what the user ultimately wants.\n"
    "CONSTRAINTS: preferences, rules, or limits stated.\n"
    "PROGRESS: what has been done so far.\n"
    "DECISIONS: key choices made and why.\n"
    "NEXT STEPS: what remains to do.\n"
    "CRITICAL CONTEXT: file paths, names, values that must not be lost.\n"
    "Be terse. Omit a section only if truly empty."
)


def estimate_tokens(messages) -> int:
    """Rough token count: sum all text content in the history, divide by 4."""
    total_chars = 0
    for msg in messages:
        for part in msg.parts:
            content = getattr(part, "content", None)
            if isinstance(content, str):
                total_chars += len(content)
            args = getattr(part, "args", None)
            if isinstance(args, str):
                total_chars += len(args)
    return total_chars // 4


def truncate_output(text: str) -> str:
    """Truncate a tool output if it exceeds the budget, keeping head + tail."""
    if len(text) <= MAX_TOOL_OUTPUT_CHARS:
        return text
    half = MAX_TOOL_OUTPUT_CHARS // 2
    return text[:half] + "\n\n[...truncated...]\n\n" + text[-half:]


def microcompact(messages: list[ModelMessage], keep_recent: int) -> list[ModelMessage]:
    """Elide tool outputs in all but the last `keep_recent` messages."""
    if len(messages) <= keep_recent:
        return messages

    boundary = len(messages) - keep_recent
    new_messages: list[ModelMessage] = []
    any_changed = False

    for index, message in enumerate(messages):
        if index >= boundary or not isinstance(message, ModelRequest):
            new_messages.append(message)
            continue

        new_parts = list(message.parts)
        changed = False
        for pos, part in enumerate(message.parts):
            if isinstance(part, (ToolReturnPart, RetryPromptPart)):
                if getattr(part, "content", None) != MICRO_PLACEHOLDER:
                    new_parts[pos] = dataclasses.replace(part, content=MICRO_PLACEHOLDER)
                    changed = True

        if changed:
            new_messages.append(dataclasses.replace(message, parts=new_parts))
            any_changed = True
        else:
            new_messages.append(message)

    return new_messages if any_changed else messages


def _safe_tail_start(messages: list[ModelMessage], keep_recent: int) -> int:
    """Find an index to split 'old' from 'recent tail' WITHOUT orphaning a
    tool call from its result.

    A ModelResponse may contain tool calls whose ToolReturnParts live in the
    FOLLOWING ModelRequest. If we start the tail on a response, those calls
    lose their results and the model breaks. So we snap the boundary forward
    to the next ModelRequest, which is always a safe cut point.
    """
    target = len(messages) - keep_recent
    if target <= 0:
        return 0
    # Walk forward from the target until we land on a ModelRequest (safe cut).
    for i in range(target, len(messages)):
        if isinstance(messages[i], ModelRequest):
            return i
    return len(messages)  # no safe cut found -> keep everything (no compaction)


async def full_compact(agent, messages: list[ModelMessage], keep_recent: int):
    """Summarize the OLD part of the history into one message, then replace it.

    Returns (new_messages, did_compact). One LLM call. The result is:
        [summary_as_user_message] + [recent_tail]
    The tail is snapped to a ModelRequest boundary so tool call/result pairs
    stay intact. Falls back to returning the input unchanged on any failure.
    """
    cut = _safe_tail_start(messages, keep_recent)
    old, tail = messages[:cut], messages[cut:]
    if len(old) < 2:
        return messages, False  # nothing meaningful to summarize

    try:
        from deps import AgentDeps
        from pathlib import Path
        result = await agent.run(
            COMPACT_SUMMARY_PROMPT,
            message_history=old,
            deps=AgentDeps(cwd=Path(".").resolve()),
        )
        summary_text = (result.output or "").strip()
    except Exception:
        return messages, False  # on any error, keep the original history

    if not summary_text:
        return messages, False

    # Wrap the summary as a synthetic user message. Framing it as prior context
    # means the NEXT compaction naturally folds it in again (recursive).
    summary_msg = ModelRequest(parts=[
        UserPromptPart(
            content=f"[Earlier conversation compacted to a summary]\n\n{summary_text}"
        )
    ])
    return [summary_msg, *tail], True
