"""
Mazdor — entry point. A coding agent built with Pydantic AI.
All logic lives in separate modules. This file is just the loop.
"""

import asyncio
from pathlib import Path

from config import TOKEN_WINDOW, COMPACT_THRESHOLD, MAX_HISTORY, KEEP_RECENT
from deps import AgentDeps
from agent_setup import agent
import tools  # noqa: F401 — importing registers the tools on the agent
from context import estimate_tokens, microcompact
from memory import summarize_session, append_session_summary
from skills import load_skills_catalog, format_skill_payload
from session import create_session, log_messages, log_error
from tui import (
    console, print_banner, print_session_id, print_status,
    print_response, print_error, print_info, print_success,
    print_skill_loaded, print_skills_list, print_compaction,
    print_trimmed, print_memory_saving, create_prompt_session,
)


async def main():
    print_banner()

    message_history = []
    cwd = Path(".").resolve()

    # Create session log
    session_id, session_file = create_session(Path(".mazdor/sessions"))
    print_session_id(session_id)

    # Set up prompt with skill autocomplete
    catalog = load_skills_catalog(cwd)
    prompt_session = create_prompt_session(list(catalog.keys()))

    while True:
        try:
            prompt = await prompt_session.prompt_async("🔨 > ")
        except (EOFError, KeyboardInterrupt):
            # Ctrl+D or Ctrl+C = exit
            prompt = "exit"

        # ---- EXIT ----
        if prompt.strip().lower() in ("exit", "quit", "q"):
            if message_history:
                print_memory_saving()
                summary = await summarize_session(agent, message_history)
                if summary:
                    append_session_summary(cwd, summary)
                    print_success(f"Saved: {summary}")
                else:
                    print_info("Nothing saved.")
            console.print("[bold]Bye![/bold]")
            break

        if not prompt.strip():
            continue

        # ---- DEBUG ----
        if prompt.strip().lower() == "debug":
            console.print(f"\n[bold]--- MESSAGE HISTORY ({len(message_history)} messages) ---[/bold]")
            for i, msg in enumerate(message_history):
                console.print(f"  [{i}] {type(msg).__name__}: {str(msg)[:150]}")
            console.print("[bold]--- END ---[/bold]\n")
            continue

        # ---- SLASH COMMANDS ----
        if prompt.strip().startswith("/"):
            skill_name = prompt.strip()[1:].lower()
            catalog = load_skills_catalog(cwd)
            if skill_name in catalog:
                skill_body = format_skill_payload(catalog[skill_name], cwd=cwd)
                prompt = f"I'm invoking the '{skill_name}' skill. Follow these instructions:\n\n{skill_body}"
                print_skill_loaded(skill_name)
            elif skill_name == "skills":
                print_skills_list(catalog)
                continue
            else:
                print_error(f"Unknown skill: '{skill_name}'. Type /skills to see available ones.")
                continue

        # ---- MICROCOMPACTION ----
        est_tokens = estimate_tokens(message_history)
        if est_tokens >= TOKEN_WINDOW * COMPACT_THRESHOLD:
            before = message_history
            message_history = microcompact(message_history, keep_recent=KEEP_RECENT)
            if message_history is not before:
                new_est = estimate_tokens(message_history)
                print_compaction(est_tokens, new_est, TOKEN_WINDOW)

        # ---- HISTORY CAP ----
        if len(message_history) > MAX_HISTORY:
            message_history = message_history[-MAX_HISTORY:]
            print_trimmed(MAX_HISTORY)

        print_status(len(message_history), estimate_tokens(message_history), TOKEN_WINDOW)

        try:
            deps = AgentDeps(cwd=cwd)
            result = await agent.run(prompt, message_history=message_history, deps=deps)
            message_history = result.all_messages()

            log_messages(session_file, result.new_messages())
            print_response(result.output)

        except Exception as e:
            print_error(f"Error: {e}")
            print_info("Clearing history to recover.")
            log_error(session_file, str(e), prompt, len(message_history))
            message_history = []


if __name__ == "__main__":
    asyncio.run(main())