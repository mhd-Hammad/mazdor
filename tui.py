"""
Mazdor TUI — Rich output + prompt_toolkit input.
Handles all display formatting. No agent logic lives here.
"""

from rich.console import Console
from rich.panel import Panel
from rich.markdown import Markdown
from rich.text import Text
from rich.theme import Theme
from prompt_toolkit import PromptSession
from prompt_toolkit.completion import WordCompleter
from prompt_toolkit.history import InMemoryHistory

# ---- THEME ----
theme = Theme({
    "tool": "bold cyan",
    "error": "bold red",
    "success": "bold green",
    "info": "dim",
    "status": "bold yellow",
    "skill": "bold magenta",
})

console = Console(theme=theme)


# ---- OUTPUT HELPERS ----

def print_banner():
    """Print the startup banner."""
    console.print()
    console.print(Panel(
        "[bold]Mazdor[/bold] — Coding Agent",
        subtitle="Type 'exit' to quit · /skills to list skills",
        border_style="bright_blue",
    ))
    console.print()


def print_session_id(session_id: str):
    """Print the session ID."""
    console.print(f"  [info]Session: {session_id}[/info]")
    console.print()


def print_status(history_len: int, tokens: int, token_window: int):
    """Print the status line showing history + token usage."""
    pct = tokens * 100 // token_window if token_window > 0 else 0
    console.print(
        f"  [status]history: {history_len} msgs · "
        f"~{tokens} tokens ({pct}% of {token_window})[/status]"
    )


def print_tool_event(msg: str):
    """Print a tool event (e.g. 'bash(command=...)')."""
    console.print(f"  [tool]{msg}[/tool]")


def print_response(text: str):
    """Print the agent's response as rendered Markdown."""
    console.print()
    try:
        md = Markdown(text)
        console.print(md)
    except Exception:
        console.print(text)
    console.print()


def print_error(text: str):
    """Print an error message."""
    console.print(f"\n  [error]{text}[/error]")


def print_info(text: str):
    """Print an info message."""
    console.print(f"  [info]{text}[/info]")


def print_success(text: str):
    """Print a success message."""
    console.print(f"  [success]{text}[/success]")


def print_skill_loaded(name: str):
    """Print skill loaded notification."""
    console.print(f"  [skill]Loaded skill: {name}[/skill]")


def print_skills_list(catalog: dict):
    """Print the available skills list."""
    if not catalog:
        console.print("\n  [info]No skills found in .mazdor/skills/[/info]\n")
        return
    console.print()
    console.print("  [bold]Available skills:[/bold]")
    for name, s in catalog.items():
        console.print(f"    [skill]/{name}[/skill] — {s['description']}")
    console.print()


def print_compaction(before: int, after: int, token_window: int):
    """Print microcompaction notification."""
    pct = after * 100 // token_window if token_window > 0 else 0
    console.print(f"  [info]microcompacted: {before} → {after} tokens (~{pct}% of window)[/info]")


def print_trimmed(max_history: int):
    """Print history trim notification."""
    console.print(f"  [info]trimmed history to {max_history} messages[/info]")


def print_memory_saving():
    """Print memory save notification."""
    console.print("  [info]Saving session memory...[/info]")


# ---- INPUT ----

def create_prompt_session(skill_names: list[str]) -> PromptSession:
    """Create a prompt_toolkit session with autocomplete for skills."""
    completions = [f"/{name}" for name in skill_names]
    completions += ["/skills", "exit", "quit", "debug"]
    completer = WordCompleter(completions, ignore_case=True)
    return PromptSession(
        history=InMemoryHistory(),
        completer=completer,
    )