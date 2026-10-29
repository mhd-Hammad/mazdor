"""
Mazdor TUI — Rich output + prompt_toolkit input.
Features: themes, progress bar, spinner, syntax highlighting, streaming.
"""

import os
import asyncio
from rich.console import Console
from rich.panel import Panel
from rich.markdown import Markdown
from rich.syntax import Syntax
from rich.text import Text
from rich.theme import Theme
from rich.progress_bar import ProgressBar
from rich.live import Live
from rich.spinner import Spinner
from rich.table import Table
from prompt_toolkit import PromptSession
from prompt_toolkit.completion import WordCompleter
from prompt_toolkit.history import InMemoryHistory
from prompt_toolkit.formatted_text import HTML

# ---- THEMES ----
THEMES = {
    "dark": Theme({
        "tool": "bold cyan",
        "error": "bold red",
        "success": "bold green",
        "info": "dim",
        "status": "bold yellow",
        "skill": "bold magenta",
        "bar.complete": "green",
        "bar.finished": "bright_green",
        "bar.pulse": "cyan",
        "heading": "bold bright_blue",
    }),
    "light": Theme({
        "tool": "bold blue",
        "error": "bold red",
        "success": "bold green",
        "info": "dim",
        "status": "bold dark_orange",
        "skill": "bold purple",
        "bar.complete": "blue",
        "bar.finished": "bright_blue",
        "bar.pulse": "blue",
        "heading": "bold blue",
    }),
    "hacker": Theme({
        "tool": "bold bright_green",
        "error": "bold bright_red",
        "success": "bold bright_green",
        "info": "green",
        "status": "bold bright_green",
        "skill": "bold bright_cyan",
        "bar.complete": "bright_green",
        "bar.finished": "bright_green",
        "bar.pulse": "bright_green",
        "heading": "bold bright_green",
    }),
}

# Load theme from env or default to dark
_theme_name = os.getenv("MAZDOR_THEME", "dark").lower()
if _theme_name not in THEMES:
    _theme_name = "dark"

console = Console(theme=THEMES[_theme_name])


# ---- TOKEN PROGRESS BAR ----

def _token_bar(tokens: int, token_window: int) -> str:
    """Build a visual token usage bar."""
    if token_window <= 0:
        return ""
    pct = min(tokens / token_window, 1.0)
    bar_width = 20
    filled = int(pct * bar_width)
    empty = bar_width - filled

    if pct < 0.4:
        color = "green"
    elif pct < 0.7:
        color = "yellow"
    else:
        color = "red"

    bar = f"[{color}]{'█' * filled}[/{color}][dim]{'░' * empty}[/dim]"
    return f"{bar} {tokens}/{token_window} ({int(pct*100)}%)"


# ---- OUTPUT HELPERS ----

def print_banner():
    """Print the startup banner."""
    console.print()
    console.print(Panel(
        f"[heading]Mazdor[/heading] — Coding Agent  [dim](theme: {_theme_name})[/dim]",
        subtitle="exit · /skills · /theme · debug",
        border_style="bright_blue",
    ))
    console.print()


def print_session_id(session_id: str):
    console.print(f"  [info]Session: {session_id}[/info]")
    console.print()


def print_status(history_len: int, tokens: int, token_window: int):
    """Print status with visual token bar."""
    bar = _token_bar(tokens, token_window)
    console.print(f"  [status]msgs: {history_len}[/status]  tokens: {bar}")


def print_tool_event(msg: str):
    """Print a tool event with syntax highlighting for commands."""
    # Highlight bash commands
    if msg.startswith("bash(command="):
        cmd = msg[len("bash(command='"):-2] if msg.endswith("')") else msg
        console.print(f"  [tool]bash[/tool]({cmd})")
    elif msg.startswith("read_file(") or msg.startswith("write_file(") or msg.startswith("edit_file("):
        console.print(f"  [tool]{msg}[/tool]")
    elif msg.startswith("skill("):
        console.print(f"  [skill]{msg}[/skill]")
    else:
        console.print(f"  [tool]{msg}[/tool]")


def print_response(text: str):
    """Print the agent's response as rendered Markdown with syntax highlighting."""
    console.print()
    try:
        md = Markdown(text)
        console.print(md)
    except Exception:
        console.print(text)
    console.print()


def stream_token(token: str):
    """Print a single token during streaming (no newline)."""
    console.print(token, end="", highlight=False)


def stream_end():
    """End a streaming response."""
    console.print()
    console.print()


def print_error(text: str):
    console.print(f"\n  [error]✗ {text}[/error]")


def print_info(text: str):
    console.print(f"  [info]{text}[/info]")


def print_success(text: str):
    console.print(f"  [success]✓ {text}[/success]")


def print_skill_loaded(name: str):
    console.print(f"  [skill]▶ Loaded skill: {name}[/skill]")


def print_skills_list(catalog: dict):
    if not catalog:
        console.print("\n  [info]No skills found in .mazdor/skills/[/info]\n")
        return
    console.print()
    table = Table(show_header=True, header_style="bold", box=None, padding=(0, 2))
    table.add_column("Skill", style="skill")
    table.add_column("Description")
    for name, s in catalog.items():
        table.add_row(f"/{name}", s['description'])
    console.print(table)
    console.print()


def print_themes_list():
    """Print available themes."""
    console.print()
    console.print("  [bold]Available themes:[/bold] (set MAZDOR_THEME in .env)")
    for name in THEMES:
        marker = " ◀ current" if name == _theme_name else ""
        console.print(f"    {name}{marker}")
    console.print()


def print_compaction(before: int, after: int, token_window: int):
    pct = after * 100 // token_window if token_window > 0 else 0
    console.print(f"  [info]⟳ microcompacted: {before} → {after} tokens (~{pct}%)[/info]")


def print_full_compaction(before: int, after: int, token_window: int):
    pct = after * 100 // token_window if token_window > 0 else 0
    console.print(f"  [status]⟳ full compaction: summarized history {before} → {after} tokens (~{pct}%)[/status]")


def print_trimmed(max_history: int):
    console.print(f"  [info]✂ trimmed to {max_history} messages[/info]")


def print_memory_saving():
    console.print("  [info]💾 Saving session memory...[/info]")


# ---- SPINNER ----

def create_spinner() -> Live:
    """Create a spinner for showing 'thinking' state."""
    return Live(
        Spinner("dots", text="[info] thinking...[/info]", style="cyan"),
        console=console,
        refresh_per_second=10,
        transient=True,
    )


# ---- INPUT ----

def create_prompt_session(skill_names: list[str]) -> PromptSession:
    """Create a prompt_toolkit session with autocomplete."""
    completions = [f"/{name}" for name in skill_names]
    completions += ["/skills", "/theme", "exit", "quit", "debug"]
    completer = WordCompleter(completions, ignore_case=True)
    return PromptSession(
        history=InMemoryHistory(),
        completer=completer,
    )

def print_steering_enqueued(text: str):
    """Notify the user their steering message was queued."""
    console.print(f"  [status]⤷ queued: {text[:60]}{'...' if len(text) > 60 else ''}[/status]")


# Only one coroutine may own stdin at a time. The background input listener
# releases it while a permission prompt is being shown, so the two prompts
# never fight over the terminal (the bug that produced the garbled
# "denied.y'? [y/n]: bash(del" line).
_input_lock = asyncio.Lock()


async def background_input(prompt_session: PromptSession, on_input, stop_event: asyncio.Event):
    """Listen for user input in the background. Calls on_input(text) when the
    user types a steering message while the agent is working.

    Runs concurrently with the agent turn. Yields stdin ownership via
    _input_lock so a permission prompt can take over cleanly. Exits when
    stop_event is set (the agent turn finished) or the task is cancelled.
    """
    while not stop_event.is_set():
        try:
            async with _input_lock:
                text = await prompt_session.prompt_async("  ⤷ ")
            if text and text.strip():
                on_input(text.strip())
        except (EOFError, KeyboardInterrupt):
            break
        except asyncio.CancelledError:
            break
        except Exception:
            break


async def ask_permission_async(prompt_session: PromptSession, command: str) -> bool:
    """Ask the user to allow a dangerous command, via prompt_toolkit.

    Uses the shared _input_lock so it does not collide with the background
    input listener under patch_stdout. Returns True only on an explicit yes.
    """
    console.print(f"  [error]⚠️  Dangerous command:[/error] {command}")
    async with _input_lock:
        try:
            answer = await prompt_session.prompt_async("  Allow? [y/N] ")
        except (EOFError, KeyboardInterrupt, asyncio.CancelledError):
            return False
    return answer.strip().lower() in ("y", "yes")
