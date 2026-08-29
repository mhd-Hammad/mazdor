"""
Mazdor dependencies — the "backpack" every tool receives via ctx.deps.
"""

from pathlib import Path
from dataclasses import dataclass, field
from typing import Callable, Literal
from pydantic import BaseModel


class Task(BaseModel):
    """A single task in the agent's plan. Validated by Pydantic."""
    description: str
    status: Literal["pending", "in_progress", "completed"] = "pending"


@dataclass
class AgentDeps:
    """Injected into every tool via ctx.deps."""
    cwd: Path
    emit: Callable[[str], None] = lambda msg: print(f"  \U0001f527 {msg}")
    ask_permission: Callable[[str], bool] = lambda cmd: (
        input(f"  \u26a0\ufe0f  Allow '{cmd}'? [y/n]: ").strip().lower() == "y"
    )
    task_store: list = field(default_factory=list)