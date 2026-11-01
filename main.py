"""
Mazdor — entry point. A coding agent built with Pydantic AI.
Uses patch_stdout to keep prompt pinned while output scrolls above.
Steering works via the same prompt: type while agent is busy, Enter enqueues it.
"""

import asyncio
from pathlib import Path

# Silence noisy third-party library logging BEFORE importing anything that
# uses it, so the terminal shows only Mazdor's own styled output.
from observability import quiet_libraries
quiet_libraries()

from prompt_toolkit.patch_stdout import patch_stdout

from config import (
    TOKEN_WINDOW, COMPACT_THRESHOLD, FULL_COMPACT_THRESHOLD,
    MAX_HISTORY, KEEP_RECENT, SANDBOX_MODE,
)
from deps import AgentDeps
from agent_setup import agent
import tools  # noqa: F401
from context import estimate_tokens, microcompact, full_compact
from executors import init_executor, shutdown_executor
from memory import summarize_session, append_session_summary, compress_memory_file
from skills import load_skills_catalog, format_skill_payload
from session import create_session, log_messages, log_error
from tui import (
    console, print_banner, print_session_id, print_status,
    print_response, print_error, print_info, print_success,
    print_skill_loaded, print_skills_list, print_compaction,
    print_full_compaction, print_trimmed, print_memory_saving,
    create_prompt_session, print_themes_list, create_spinner,
    print_steering_enqueued, background_input, ask_permission_async,
)


async def main():
    import contextlib
    _mcp_stack = contextlib.AsyncExitStack()  # holds MCP connections; closed at exit

    print_banner()
    from observability import init_observability
    init_observability()  # turns on Opik tracing if OPIK_ENABLED (else no-op)
    console.print("  [info]Type while agent works + Enter to steer mid-turn[/info]\n")

    message_history = []
    cwd = Path(".").resolve()

    session_id, session_file = create_session(Path(".mazdor/sessions"))
    print_session_id(session_id)

    # Pick where the bash tool runs (local or docker sandbox). Falls back to
    # local if docker isn't available, so a sandbox misconfig never blocks startup.
    try:
        init_executor(SANDBOX_MODE, workspace=cwd)
        if SANDBOX_MODE == "docker":
            print_info("🐳 Sandbox ON: bash runs inside a Docker container.")
    except Exception as e:
        print_error(f"Sandbox init failed ({e}); falling back to local execution.")
        init_executor("none", workspace=cwd)

    catalog = load_skills_catalog(cwd)
    prompt_session = create_prompt_session(list(catalog.keys()))

    # Open MCP server connections (if MCP_ENABLED). Entering the agent's async
    # context starts every attached MCP toolset (launches stdio subprocesses,
    # does handshakes, discovers tools). The stack is closed in main()'s finally
    # so connections shut down cleanly. No-op if disabled / no servers.
    from config import MCP_ENABLED
    if MCP_ENABLED:
        try:
            await _mcp_stack.enter_async_context(agent)
            n = len(getattr(agent, "toolsets", []) or [])
            if n:
                print_info(f"🔌 MCP ON: connected to {n} server(s).")
        except Exception as e:
            print_error(f"MCP connect failed ({str(e)[:80]}); continuing without it.")

    with patch_stdout(raw=True):
        while True:
            try:
                prompt = await prompt_session.prompt_async("\U0001f528 > ")
            except (EOFError, KeyboardInterrupt):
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
                    # Compress MEMORY.md so duplicates/superseded notes don't pile up.
                    if await compress_memory_file(agent, cwd):
                        print_info("Compressed MEMORY.md (merged/dropped stale notes).")
                shutdown_executor()  # stop the sandbox container if one is running
                await _mcp_stack.aclose()  # shut down MCP server connections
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

            # ---- COMPACTION (check FULL first, then micro) ----
            est_tokens = estimate_tokens(message_history)

            # FULL compaction: LLM-summarize old messages into one recap.
            if est_tokens >= TOKEN_WINDOW * FULL_COMPACT_THRESHOLD:
                new_history, did = await full_compact(
                    agent, message_history, keep_recent=KEEP_RECENT
                )
                if did:
                    message_history = new_history
                    new_est = estimate_tokens(message_history)
                    print_full_compaction(est_tokens, new_est, TOKEN_WINDOW)
                    est_tokens = new_est

            # MICROcompaction: elide old tool outputs (no LLM call).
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
                # Permission prompts go through prompt_toolkit (no raw input()),
                # sharing the stdin lock with the background listener.
                deps = AgentDeps(
                    cwd=cwd,
                    ask_permission=lambda cmd: ask_permission_async(prompt_session, cmd),
                )

                # Run the agent turn and a live input listener concurrently.
                # While the agent works, anything the user types is enqueued
                # into the running turn as a steering message — the terminal
                # stays responsive because input has its own task.
                result = await _run_turn_with_steering(
                    prompt, message_history, deps, prompt_session,
                )

                message_history = result.all_messages()
                log_messages(session_file, result.new_messages())
                print_response(result.output)

            except Exception as e:
                print_error(f"Error: {e}")
                print_info("Clearing history to recover.")
                log_error(session_file, str(e), prompt, len(message_history))
                message_history = []


async def _run_turn_with_steering(prompt, message_history, deps, prompt_session):
    """Run one agent turn while a background input listener stays live.

    The agent iteration runs as one task; background_input runs as another.
    When the user types during the turn, it is enqueued into the active run
    via run.enqueue(...). The listener is stopped and cancelled once the turn
    completes.
    """
    async with agent.iter(prompt, message_history=message_history, deps=deps) as run:

        def on_steer(text: str):
            run.enqueue(text, priority="asap")
            print_steering_enqueued(text)

        stop_event = asyncio.Event()
        listener = asyncio.create_task(
            background_input(prompt_session, on_steer, stop_event)
        )

        try:
            async for _node in run:
                pass  # steering is injected concurrently by the listener
        finally:
            stop_event.set()
            listener.cancel()
            try:
                await listener
            except (asyncio.CancelledError, Exception):
                pass

    return run.result


if __name__ == "__main__":
    asyncio.run(main())