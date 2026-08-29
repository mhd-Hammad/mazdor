"""
Mazdor - A coding agent built with Pydantic AI
Features: 4 core tools, AgentDeps, event system, session log, todo planning
"""

import asyncio
import subprocess
import json
import uuid
import dataclasses
from pathlib import Path
from datetime import datetime, timezone
from dataclasses import dataclass, field
from typing import Callable, Literal
from dotenv import load_dotenv
from pydantic_ai import Agent, RunContext
from pydantic_ai.models.groq import GroqModel
from pydantic_ai.messages import ModelMessage, ModelRequest, ToolReturnPart, RetryPromptPart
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

# ---- SKILLS SYSTEM (Lesson 4: progressive disclosure) ----
# Skills are workflow packages in .mazdor/skills/<name>/SKILL.md.
# Tier 1: catalog (one line per skill) — always in system prompt.
# Tier 2: full SKILL.md body — loaded when user types /<name> or agent calls skill tool.
# Tier 3: bundled files — agent reads them on demand via read_file or bash.

SKILLS_DIR = ".mazdor/skills"


def parse_frontmatter(text: str) -> tuple[dict, str]:
    """Parse YAML-like frontmatter from a SKILL.md file.

    Returns (metadata_dict, body_text).
    Frontmatter is between --- markers at the top of the file.
    """
    if not text.startswith("---"):
        return {}, text

    parts = text.split("---", 2)
    if len(parts) < 3:
        return {}, text

    meta = {}
    for line in parts[1].strip().splitlines():
        if ":" in line:
            key, val = line.split(":", 1)
            meta[key.strip()] = val.strip()

    body = parts[2].strip()
    return meta, body


def load_skills_catalog(cwd: Path) -> dict[str, dict]:
    """Scan .mazdor/skills/ and return {name: {description, path, meta, body}}.

    Only reads frontmatter for the catalog. The body is available but not
    injected into the prompt until the skill is invoked (tier 2).
    """
    skills_dir = cwd / SKILLS_DIR
    if not skills_dir.exists():
        return {}

    catalog = {}
    for skill_folder in sorted(skills_dir.iterdir()):
        skill_md = skill_folder / "SKILL.md"
        if not skill_md.exists():
            continue
        try:
            text = skill_md.read_text(encoding="utf-8")
            meta, body = parse_frontmatter(text)
            name = meta.get("name", skill_folder.name)
            desc = meta.get("description", "No description.")
            catalog[name] = {
                "name": name,
                "description": desc,
                "path": str(skill_md),
                "meta": meta,
                "body": body,
                "resource_dir": str(skill_folder),
            }
        except Exception:
            continue  # skip broken skill files

    return catalog


def format_skill_payload(skill: dict, cwd: Path) -> str:
    """Format a skill for tier-2 loading: body + manifest of bundled files."""
    payload = skill["body"]

    # List bundled files (anything in the skill folder that is not SKILL.md)
    resource_dir = Path(skill["resource_dir"])
    files = [f.name for f in resource_dir.iterdir()
             if f.is_file() and f.name != "SKILL.md"]

    if files:
        rel_dir = resource_dir.relative_to(cwd)
        listing = "\n".join(f"- {rel_dir}/{name}" for name in files)
        payload += (
            f"\n\nBundled files for this skill (use these EXACT paths):\n"
            f"{listing}\n"
            "Read them with the `read` tool; run scripts with `bash`."
        )

    return payload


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

    # LAYER 3b: load .mazdor/MEMORY.md (auto-extracted session summaries).
    memory_md = ctx.deps.cwd / ".mazdor" / "MEMORY.md"
    if memory_md.exists():
        try:
            memories = memory_md.read_text(encoding="utf-8").strip()
            if memories:
                prompt += f"\n\n# From .mazdor/MEMORY.md\n{memories}"
        except Exception:
            pass

    # LAYER 3c: Skills catalog (tier 1 — one-line descriptions, always loaded).
    # Full skill body loads only when invoked (tier 2, via /name or the skill tool).
    catalog = load_skills_catalog(ctx.deps.cwd)
    if catalog:
        lines = [f"- /{name}: {s['description']}" for name, s in catalog.items()]
        prompt += "\n\n# Available Skills (type /name to invoke)\n" + "\n".join(lines)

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
        return truncate_output(content)  # cap oversized file reads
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


# ---- TOOL: skill ----
# Tier 2 of progressive disclosure: loads the full SKILL.md body + file manifest.
# The agent calls this when it decides a skill is relevant, or the harness calls it
# when the user types /<skill-name>.

@agent.tool
def skill(ctx: RunContext[AgentDeps], name: str) -> str:
    """Load a skill by name. Returns the full instructions and bundled file list.

    Args:
        name: The skill name (e.g. 'new-module', 'code-review', 'test-file').
    """
    ctx.deps.emit(f"skill(name='{name}')")
    catalog = load_skills_catalog(ctx.deps.cwd)
    found = catalog.get(name)
    if not found:
        available = ", ".join(catalog.keys()) if catalog else "none"
        return f"Error: Skill '{name}' not found. Available: {available}"
    return format_skill_payload(found, cwd=ctx.deps.cwd)


# TODO: LSP INTEGRATION (Lesson 4 — not implemented)
# Channel 1 (active): Add an `lsp` tool with ops: definition, references, hover, diagnostics.
#   One call returns exact file:line:column instead of speculative file reads.
# Channel 2 (passive): Diagnostics Enricher — after every .py write/edit, auto-run
#   ty/pyright and append errors to the tool result. Max 10 errors, silent on clean files.
# Requires: background LSP server process (ty server), JSON-RPC client, initialize handshake.
# Would have caught the main.py corruption instantly (return outside function).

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



# TODO: PATH VALIDATION / SANDBOX SEAM (Lesson 3 — not implemented)
# Add validate_path(ctx, path) that ensures resolved path stays within ctx.deps.cwd.
# Apply to read_file, write_file, edit_file before any file operation.
# Also add the executor abstraction (select_executor) for future Docker/Modal backends:
#   executor = select_executor(mode)  # "none" | "docker" | "modal"
#   result = await executor.run(command)
# Currently all tools run directly on host via subprocess.run.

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
        output = output if output.strip() else f"Command completed. Exit code: {result.returncode}"
        return truncate_output(output)  # cap oversized outputs to prevent token-limit crashes
    except subprocess.TimeoutExpired:
        return "Error: Command timed out after 30 seconds."
    except Exception as e:
        return f"Error running command: {e}"


# ---- TOKEN BUDGET ----
# The effective context window. Read from .env so it adapts when you swap models.
# Set TOKEN_WINDOW in .env to override (e.g. TOKEN_WINDOW=32000 for a bigger model).
# Default: 8000 (conservative, safe for Groq free tier rate limits).
TOKEN_WINDOW = int(os.getenv("TOKEN_WINDOW", "8000"))
COMPACT_THRESHOLD = 0.40        # fire microcompaction at 40% of window (aggressive for small windows)
MAX_TOOL_OUTPUT_CHARS = int(os.getenv("MAX_TOOL_OUTPUT_CHARS", "4000"))  # truncate single outputs


def estimate_tokens(messages) -> int:
    """Rough token count: sum all text content in the history, divide by 4."""
    total_chars = 0
    for msg in messages:
        for part in msg.parts:
            content = getattr(part, "content", None)
            if isinstance(content, str):
                total_chars += len(content)
            # Also count tool args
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


# ---- MICROCOMPACTION ----
# The lightest touch of compaction (no LLM call), straight from Lesson 4.
# Tool outputs are the bulkiest, most disposable part of the history: the agent
# already read them and acted on them, so the conclusion lives on in later
# messages. We replace OLD tool outputs (outside the recent tail) with a tiny
# placeholder. The tool CALL stays, so the agent can re-run the tool if needed.
# This only touches the in-memory list we send to Groq — the JSONL log keeps
# the full, real content.

MICRO_PLACEHOLDER = "[tool output elided by microcompaction]"


def microcompact(messages: list[ModelMessage], keep_recent: int) -> list[ModelMessage]:
    """Elide tool outputs in all but the last `keep_recent` messages.

    Args:
        messages: the full message history.
        keep_recent: how many of the most recent messages to leave untouched (the tail).
    """
    if len(messages) <= keep_recent:
        return messages  # nothing old enough to compact

    boundary = len(messages) - keep_recent  # index where the recent tail starts
    new_messages: list[ModelMessage] = []
    any_changed = False  # track whether we elided anything at all

    for index, message in enumerate(messages):
        # Keep the recent tail and anything that is not a ModelRequest untouched.
        if index >= boundary or not isinstance(message, ModelRequest):
            new_messages.append(message)
            continue

        # For older ModelRequests, swap tool-output parts for the placeholder.
        new_parts = list(message.parts)
        changed = False
        for pos, part in enumerate(message.parts):
            if isinstance(part, (ToolReturnPart, RetryPromptPart)):
                # Only elide if it is not already the placeholder (idempotent).
                if getattr(part, "content", None) != MICRO_PLACEHOLDER:
                    new_parts[pos] = dataclasses.replace(part, content=MICRO_PLACEHOLDER)
                    changed = True

        if changed:
            new_messages.append(dataclasses.replace(message, parts=new_parts))
            any_changed = True
        else:
            new_messages.append(message)

    # If nothing was elided, return the ORIGINAL list so callers can detect
    # "no change" via identity (msg is before) and stay quiet.
    return new_messages if any_changed else messages


# TODO: FULL COMPACTION (Lesson 4 — not implemented)
# At 80% of TOKEN_WINDOW, fire an LLM-based summarization:
#   1. LLM summarizes old messages into a 6-part template
#      (goal, constraints, progress, key decisions, next steps, critical context)
#   2. Build: [summary_message] + [recent_tail]
#   3. Replace message_history with the compacted version
# The summary becomes a synthetic user message that successive compactions merge.
# Use a Compaction Boundary to keep tool calls paired with their results.
# Skipped for now: on 8K window the summary + tail would nearly fill the budget.

# TODO: MEMORY COMPRESSION (Lesson 4 — not implemented)
# Periodically rewrite MEMORY.md in place, merging duplicate/contradictory entries.
# e.g. "added hello_boy" + "reverted hello_boy" -> "briefly added hello_boy, then reverted"
# One LLM call to compress. Fixes the stale-entry problem we observed.
# See compress_memory_file() in Decode's src/decode/memory/extract.py.

# ---- MEMORY.MD (session summaries on exit) ----
SUMMARY_PROMPT = (
    "You are summarizing a coding session. Write ONE short sentence (max 20 words) "
    "describing what the user did or asked about. Always provide a summary. "
    "Examples: 'Created greet.py and ran it successfully.' or 'Explored project structure.'"
)


async def summarize_session(message_history: list) -> str | None:
    """One LLM call to distill the session into a single sentence."""
    if len(message_history) < 2:
        return None
    try:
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
    # Cap at 200 lines (drop oldest bullets)
    while len(lines) > 200:
        for i, line in enumerate(lines):
            if line.startswith("- "):
                lines.pop(i)
                break
        else:
            break
    memory_file.write_text("\n".join(lines) + "\n", encoding="utf-8")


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
    MAX_HISTORY = 8
    # Microcompaction: how many recent messages to leave fully intact (the tail).
    # Older tool outputs get elided to a placeholder before the count-based chop.
    KEEP_RECENT = 6

    while True:
        prompt = input("🔨 > ")

        if prompt.strip().lower() in ("exit", "quit", "q"):
            if message_history:
                print("  \U0001f4be Saving session memory...")
                summary = await summarize_session(message_history)
                if summary:
                    append_session_summary(Path(".").resolve(), summary)
                    print(f"  \u2705 Saved: {summary}")
                else:
                    print("  \u2796 Nothing saved.")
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

        # ---- SLASH COMMANDS: /skill-name ----
        # Intercepts /<name> and loads the skill directly into the prompt.
        # The skill body becomes part of the user's message so the agent sees
        # the full instructions for the workflow without using a tool call.
        if prompt.strip().startswith("/"):
            skill_name = prompt.strip()[1:].lower()
            catalog = load_skills_catalog(Path(".").resolve())
            if skill_name in catalog:
                skill_body = format_skill_payload(catalog[skill_name], cwd=Path(".").resolve())
                prompt = f"I'm invoking the '{skill_name}' skill. Follow these instructions:\n\n{skill_body}"
                print(f"  \U0001f4e6 Loaded skill: {skill_name}")
            elif skill_name == "skills":
                # /skills — list all available skills
                if catalog:
                    print("\n  Available skills:")
                    for name, s in catalog.items():
                        print(f"    /{name} — {s['description']}")
                    print()
                else:
                    print("\n  No skills found in .mazdor/skills/\n")
                continue
            else:
                print(f"  \u274c Unknown skill: '{skill_name}'. Type /skills to see available ones.")
                continue

        # Microcompaction (Lesson 4): fires at 60% of the token window.
        # Elides OLD tool outputs to a placeholder — no LLM call.
        est_tokens = estimate_tokens(message_history)
        if est_tokens >= TOKEN_WINDOW * COMPACT_THRESHOLD:
            before = message_history
            message_history = microcompact(message_history, keep_recent=KEEP_RECENT)
            if message_history is not before:
                new_est = estimate_tokens(message_history)
                print(f"  🗜️  [microcompacted: {est_tokens} → {new_est} tokens (~{new_est*100//TOKEN_WINDOW}% of window)]")

        # Backstop: hard-cap the number of messages (crude count-based trim).
        if len(message_history) > MAX_HISTORY:
            message_history = message_history[-MAX_HISTORY:]
            print(f"  ✂️  [trimmed history to {MAX_HISTORY} messages]")

        print(f"  📊 [history: {len(message_history)} messages, ~{estimate_tokens(message_history)} tokens ({estimate_tokens(message_history)*100//TOKEN_WINDOW}% of {TOKEN_WINDOW})]")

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
