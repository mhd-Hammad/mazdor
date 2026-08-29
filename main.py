"""
Mazdor — entry point. A coding agent built with Pydantic AI.
Uses patch_stdout to keep prompt pinned while output scrolls above.
Steering works via the same prompt: type while agent is busy, Enter enqueues it.
"""

import asyncio
from pathlib import Path

from prompt_toolkit.patch_stdout import patch_stdout

from config import TOKEN_WINDOW, COMPACT_THRESHOLD, MAX_HISTORY, KEEP_RECENT
from deps import AgentDeps
from agent_setup import agent
import tools  # noqa: F401
from context import estimate_tokens, microcompact
from memory import summarize_session, append_session_summary
from skills import load_skills_catalog, format_skill_payload
from session import create_session, log_messages, log_error
from tui import (
    console, print_banner, print_session_id, print_status,
    print_response, print_error, print_info, print_success,
    print_skill_loaded, print_skills_list, print_compaction,
    print_trimmed, print_memory_saving, create_prompt_session,
    print_themes_list, create_spinner,
    print_steering_enqueued,
)


async def main():
    print_banner()
    console.print("  [info]Type while agent works + Enter to steer mid-turn[/info]\n")

    message_history = []
    cwd = Path(".").resolve()

    session_id, session_file = create_session(Path(".mazdor/sessions"))
    print_session_id(session_id)

    catalog = load_skills_catalog(cwd)
    prompt_session = create_prompt_session(list(catalog.keys()))

    # Track whether the agent is currently running
    agent_busy = False
    # The active agent.iter() run — steering messages enqueue here
    active_run = None

    with patch_stdout(raw=True):
        while True:
            try:
                prompt = await prompt_session.prompt_async("\U0001f528 > ")
            except (EOFError, KeyboardInterrupt):
                prompt = "exit"

            # ---- STEERING: if agent is busy, enqueue the message ----
            if agent_busy and active_run is not None:
                if prompt.strip():
                    active_run.enqueue(prompt.strip(), priority="asap")
                    print_steering_enqueued(prompt.strip())
                continue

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
                cmd = prompt.strip()[1:].lower()
                catalog = load_skills_catalog(cwd)
                if cmd in catalog:
                    skill_body = format_skill_payload(catalog[cmd], cwd=cwd)
                    prompt = f"I'm invoking the '{cmd}' skill. Follow these instructions:\n\n{skill_body}"
                    print_skill_loaded(cmd)
                elif cmd == "skills":
                    print_skills_list(catalog)
                    continue
                elif cmd == "theme":
                    print_themes_list()
                    continue
                else:
                    print_error(f"Unknown command: '/{cmd}'. Type /skills or /theme.")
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
                agent_busy = True

                # Run agent with agent.iter() — steering can happen via the prompt above
                async with agent.iter(prompt, message_history=message_history, deps=deps) as run:
                    active_run = run
                    async for node in run:
                        pass  # each step processes; steering checked on next prompt_async

                result = run.result
                message_history = result.all_messages()
                log_messages(session_file, result.new_messages())
                print_response(result.output)

            except Exception as e:
                print_error(f"Error: {e}")
                print_info("Clearing history to recover.")
                log_error(session_file, str(e), prompt, len(message_history))
                message_history = []

            finally:
                agent_busy = False
                active_run = None


if __name__ == "__main__":
    asyncio.run(main())