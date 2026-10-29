"""
Mazdor dependencies — the "backpack" every tool receives via ctx.deps.
"""

from pathlib import Path
from dataclasses import dataclass, field
from typing import Awaitable, Callable, Literal
from pydantic import BaseModel
from tui import print_tool_event


class Task(BaseModel):
    """A single task in the agent's plan. Validated by Pydantic."""
    description: str
    status: Literal["pending", "in_progress", "completed"] = "pending"


async def _deny_by_default(cmd: str) -> bool:
    """Fallback permission handler. Denies unless main.py injects a real
    prompt-backed handler. Denying is the safe default."""
    return False


@dataclass
class AgentDeps:
    """Injected into every tool via ctx.deps."""
    cwd: Path
    emit: Callable[[str], None] = lambda msg: print_tool_event(msg)
    # Async so it can prompt through prompt_toolkit without a blocking input().
    # main.py injects a handler backed by tui.ask_permission_async.
    ask_permission: Callable[[str], Awaitable[bool]] = _deny_by_default
    task_store: list = field(default_factory=list)