"""
Mazdor context management — token estimation, truncation, and microcompaction.
Only touches the in-memory message list. The JSONL log keeps full content.
"""

import dataclasses
from pydantic_ai.messages import ModelMessage, ModelRequest, ToolReturnPart, RetryPromptPart
from config import MAX_TOOL_OUTPUT_CHARS

MICRO_PLACEHOLDER = "[tool output elided by microcompaction]"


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