"""
Mazdor - A coding agent built with Pydantic AI
Features: 4 core tools, AgentDeps, event system, session log, todo planning
"""

import asyncio
import subprocess
import json
import uuid
from pathlib import Path
from datetime import datetime, timezone
from dataclasses import dataclass, field
from typing import Callable, Literal
from dotenv import load_dotenv
from pydantic_ai import Agent, RunContext
from pydantic_ai.models.groq import GroqModel
from pydantic import BaseModel

# Load API key from .env
load_dotenv()


# ---- AGENT DEPS ----
# This is the "backpack" that every tool receives via ctx.deps.
# Contains: where to work (cwd), how to communicate (emit, ask_permission), and task plan.


# Task model — validated by Pydantic when LLM sends tasks
class Task(BaseModel):
    description: str
    status: Literal["pending", "in_progress", "completed"] = "pending"


@dataclass
class AgentDeps:
    cwd: Path                                          # working directory
    emit: Callable[[str], None] = lambda msg: print(f"  🔧 {msg}")  # how to show events
    ask_permission: Callable[[str], bool] = lambda cmd: (
        input(f"  ⚠️  Allow '{cmd}'? [y/n]: ").strip().lower() == "y"
    )  # how to ask human for permission
    task_store: list = field(default_factory=list)      # the agent's current plan


# ---- MODEL BUILDER ----
# Reads LLM_PROVIDER and LLM_MODEL from .env
# Change the model by editing .env — no code changes needed.
import os

def build_model():
    provider = os.getenv("LLM_PROVIDER", "groq")
    model_name = os.getenv("LLM_MODEL", "qwen/qwen3.6-27b")

    if provider == "groq":
        return GroqModel(model_name)
    else:
        raise ValueError(f"Unsupported LLM_PROVIDER: {provider}. Supported: groq")


# Create the model (config-driven)
model = build_model()

# ---- BASE SYSTEM PROMPT ----
# The fixed core rules. Project-specific rules come from AGENTS.md (see below).
BASE_SYSTEM_PROMPT = (
    "You are Mazdor, a coding agent running on Windows.\n"
    "You help users write, read, edit, and run code.\n\n"
    "Rules:\n"
    "- Use WINDOWS commands: dir (not ls), type (not cat), del (not rm)\n"
    "- Keep responses short and to the point\n"
    "- Only read files when necessary for the task\n"
    "- When editing code, use edit_file for small changes, write_file only for new files\n"
    "- For multi-step tasks, use todo_write first to create a plan, then work through it\n"
    "- Update the plan with todo_write as you complete steps\n"
    "- If a previous turn hit a token limit, the harness clears your message history.\n"
    "  You lose all context from that session. This is automatic — not something you control.\n"
    "  If the user seems confused, explain that the system had to reset due to a token limit.\n"
)

# Create the agent. No static system_prompt — we build it dynamically below.
# deps_type tells Pydantic AI: "every tool gets AgentDeps via ctx.deps"
agent = Agent(
    model,
    deps_type=AgentDeps,
)


# ---- DYNAMIC INSTRUCTIONS (system prompt assembly) ----
# @agent.instructions runs FRESH on every agent.run(). Unlike a static prompt,
# it can read files at runtime. This is where context engineering lives:
# we assemble the base prompt + project memory (AGENTS.md) each turn.
@agent.instructions
def system_prompt(ctx: RunContext[AgentDeps]) -> str:
    prompt = BASE_SYSTEM_PROMPT

    # LAYER 3 (persistent memory): load AGENTS.md if it exists.
    # These are project rules you write by hand. Injected every turn.
    agents_md = ctx.deps.cwd / "AGENTS.md"
    if agents_md.exists():
        try:
            rules = agents_md.read_text(encoding="utf-8").strip()
            if rules:
                # Provenance header, like Decode does, so it is clear where this came from.
                prompt += f"\n\n# From AGENTS.md\n{rules}"
        except Exception:
            pass  # never let a memory-file read break the turn

    return prompt


# ---- TOOL: read_file ----
# This is how Pydantic AI registers tools.
# The decorator @agent.tool tells Pydantic AI:
#   1. Generate a JSON schema from the type hints (path: str)
#   2. Send that schema to the LLM so it knows this tool exists
#   3. When LLM calls it, execute this function and feed result back
#
# In YOUR schedule agent, you wrote the schema manually (~80 lines).
# Here, the type hints DO it for you. That's the framework magic.

@agent.tool
def read_file(ctx: RunContext[AgentDeps], path: str) -> str:
    """Read the contents of a file and return it as text.

    Args:
        path: The path to the file to read.
    """
    ctx.deps.emit(f"read_file(path='{path}')")
    try:
        file_path = ctx.deps.cwd / path  # ← resolve relative to cwd
        if not file_path.exists():
            return f"Error: File '{path}' does not exist."
        if not file_path.is_file():
            return f"Error: '{path}' is not a file."
        content = file_path.read_text(encoding="utf-8")
        return content
    except Exception as e:
        return f"Error reading file: {e}"


# ---- TOOL: write_file ----
# Creates a new file or overwrites an existing one.

@agent.tool
def write_file(ctx: RunContext[AgentDeps], path: str, content: str) -> str:
    """Create or overwrite a file with the given content.

    Args:
        path: The path to the file to write.
        content: The text content to write into the file.
    """
    ctx.deps.emit(f"write_file(path='{path}', {len(content)} chars)")
    try:
        file_path = ctx.deps.cwd / path  # ← resolve relative to cwd
        file_path.parent.mkdir(parents=True, exist_ok=True)
        file_path.write_text(content, encoding="utf-8")
        return f"Successfully wrote to '{path}' ({len(content)} characters)."
    except Exception as e:
        return f"Error writing file: {e}"


# ---- TOOL: edit_file ----
# Surgical find-and-replace. Finds an exact string in a file and replaces it.
# The LLM reads the file first, then calls edit with the exact text to change.
# Rules:
#   - old_string must match EXACTLY (whitespace included)
#   - Must match exactly ONE place in the file (0 = not found, 2+ = ambiguous)

@agent.tool
def edit_file(ctx: RunContext[AgentDeps], path: str, old_string: str, new_string: str) -> str:
    """Edit a file by replacing an exact string with a new string.

    Args:
        path: The path to the file to edit.
        old_string: The exact text to find in the file (must be unique).
        new_string: The text to replace it with.
    """
    ctx.deps.emit(f"edit_file(path='{path}')")
    ctx.deps.emit(f"  old: '{old_string[:50]}...'")
    ctx.deps.emit(f"  new: '{new_string[:50]}...'")
    try:
        file_path = ctx.deps.cwd / path  # ← resolve relative to cwd
        if not file_path.exists():
            return f"Error: File '{path}' does not exist."

        content = file_path.read_text(encoding="utf-8")

        # Count occurrences
        count = content.count(old_string)
        if count == 0:
            return f"Error: Could not find the text in '{path}'. Make sure it matches exactly."
        if count > 1:
            return f"Error: Found {count} matches in '{path}'. The text must be unique. Include more context."

        # Replace
        new_content = content.replace(old_string, new_string, 1)
        file_path.write_text(new_content, encoding="utf-8")
        return f"Successfully edited '{path}' (replaced 1 occurrence)."
    except Exception as e:
        return f"Error editing file: {e}"


# ---- TOOL: todo_write ----
# The agent writes its plan here. Overwrites the entire list each time.
# This keeps the plan fresh — no drift from the LLM's actual intent.

@agent.tool
def todo_write(ctx: RunContext[AgentDeps], tasks: list[Task]) -> str:
    """Write or update the task plan. Send the FULL list every time.

    Args:
        tasks: The complete list of tasks with their current status.
    """
    ctx.deps.task_store[:] = tasks  # overwrite in place
    ctx.deps.emit("📋 Plan updated:")
    for t in tasks:
        icon = {"pending": "[ ]", "in_progress": "[~]", "completed": "[x]"}[t.status]
        ctx.deps.emit(f"  {icon} {t.description}")
    return f"Updated task list ({len(tasks)} task(s))."


# ---- DANGEROUS COMMANDS LIST ----
# Commands that could damage your system. Agent must ask before running these.
DANGEROUS_PATTERNS = [
    "del ", "del/", "rmdir", "rm ", "rm -",     # deleting
    "format", "diskpart",                        # disk operations
    "shutdown", "restart",                       # system power
    "reg ", "regedit",                           # registry
    "net user", "net localgroup",                # user management
    "takeown", "icacls",                         # permissions
    "powershell -enc", "iex(",                   # encoded/remote execution
    "curl | bash", "wget | bash",               # pipe to shell
    "> nul", "2>nul",                           # hiding output (suspicious)
    "taskkill",                                  # killing processes
]


def is_dangerous(command: str) -> bool:
    """Check if a command matches any dangerous pattern."""
    cmd_lower = command.lower()
    return any(pattern in cmd_lower for pattern in DANGEROUS_PATTERNS)


# ---- TOOL: bash ----
# The most powerful tool. Runs any shell command.
# Asks permission ONLY for dangerous commands. Safe ones run automatically.

@agent.tool
def bash(ctx: RunContext[AgentDeps], command: str) -> str:
    """Run a shell command and return the output.

    Args:
        command: The shell command to execute.
    """
    ctx.deps.emit(f"bash(command='{command}')")

    # Check if dangerous — ask permission via deps
    if is_dangerous(command):
        ctx.deps.emit("⚠️  DANGEROUS COMMAND DETECTED!")
        if not ctx.deps.ask_permission(command):
            ctx.deps.emit("❌ Command denied by user.")
            return "Error: Command was denied by the user for safety reasons."

    try:
        result = subprocess.run(
            command,
            shell=True,
            capture_output=True,
            text=True,
            timeout=30,
            cwd=ctx.deps.cwd,  # ← run commands FROM the project directory
        )
        output = ""
        if result.stdout:
            output += result.stdout
        if result.stderr:
            output += f"\nSTDERR:\n{result.stderr}"
        output += f"\nExit code: {result.returncode}"
        return output if output.strip() else f"Command completed. Exit code: {result.returncode}"
    except subprocess.TimeoutExpired:
        return "Error: Command timed out after 30 seconds."
    except Exception as e:
        return f"Error running command: {e}"


async def main():
    print("\n🔨 Mazdor - Coding Agent")
    print("Type 'exit' to quit.\n")

    # Session memory — carries messages across turns
    message_history = []

    # ---- SESSION LOG SETUP ----
    # Create sessions folder
    sessions_dir = Path(".mazdor/sessions")
    sessions_dir.mkdir(parents=True, exist_ok=True)

    # Each run = one session file (timestamped + uuid)
    session_id = f"{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}_{uuid.uuid4().hex[:8]}"
    session_file = sessions_dir / f"{session_id}.jsonl"

    # Write session metadata as first line
    meta = {"type": "session", "session_id": session_id, "cwd": str(Path(".").resolve()), "created_at": datetime.now(timezone.utc).isoformat()}
    with session_file.open("a", encoding="utf-8") as f:
        f.write(json.dumps(meta) + "\n")

    print(f"  📝 Session: {session_id}\n")

    # TODO: Add --resume flag to load a previous session's messages on startup.
    # Would read the JSONL file and populate message_history with last N messages.
    # Skipping for now to avoid token overflow on small context models.

    # Max messages to keep in context (prevents token overflow)
    MAX_HISTORY = 12

    while True:
        prompt = input("🔨 > ")

        if prompt.strip().lower() in ("exit", "quit", "q"):
            print("Bye!")
            break

        if not prompt.strip():
            continue

        # Debug: show raw message history
        if prompt.strip().lower() == "debug":
            print(f"\n--- MESSAGE HISTORY ({len(message_history)} messages) ---")
            for i, msg in enumerate(message_history):
                print(f"  [{i}] {type(msg).__name__}: {str(msg)[:150]}")
            print("--- END ---\n")
            continue

        # Trim history if too long (simple compaction: keep recent)
        if len(message_history) > MAX_HISTORY:
            message_history = message_history[-MAX_HISTORY:]
            print(f"  ✂️  [trimmed history to {MAX_HISTORY} messages]")

        print(f"  📊 [history: {len(message_history)} messages]")

        try:
            # Create deps with current working directory
            deps = AgentDeps(cwd=Path(".").resolve())

            # Pass message_history AND deps
            result = await agent.run(prompt, message_history=message_history, deps=deps)

            # Update history with everything that happened this turn
            message_history = result.all_messages()

            # ---- SAVE TO SESSION LOG ----
            # Append the new messages from this turn to the JSONL file
            new_messages = result.new_messages()
            if new_messages:
                entry = {"type": "messages", "messages": [str(m) for m in new_messages]}
                with session_file.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(entry) + "\n")

            print(f"\n{result.output}\n")

        except Exception as e:
            print(f"\n  ❌ Error: {e}")
            print(f"  Clearing history to recover.\n")

            # Log the failed turn before wiping history
            # This preserves what happened for debugging / future --resume
            fail_entry = {
                "type": "error",
                "error": str(e),
                "prompt": prompt,
                "history_len": len(message_history),
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
            with session_file.open("a", encoding="utf-8") as f:
                f.write(json.dumps(fail_entry) + "\n")

            message_history = []


if __name__ == "__main__":
    asyncio.run(main())
