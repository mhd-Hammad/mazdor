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


async def main():
    print("\n\U0001f528 Mazdor - Coding Agent")
    print("Type 'exit' to quit.\n")

    message_history = []

    # Create session log
    session_id, session_file = create_session(Path(".mazdor/sessions"))
    print(f"  \U0001f4dd Session: {session_id}\n")

    while True:
        prompt = input("\U0001f528 > ")

        # ---- EXIT ----
        if prompt.strip().lower() in ("exit", "quit", "q"):
            if message_history:
                print("  \U0001f4be Saving session memory...")
                summary = await summarize_session(agent, message_history)
                if summary:
                    append_session_summary(Path(".").resolve(), summary)
                    print(f"  \u2705 Saved: {summary}")
                else:
                    print("  \u2796 Nothing saved.")
            print("Bye!")
            break

        if not prompt.strip():
            continue

        # ---- DEBUG ----
        if prompt.strip().lower() == "debug":
            print(f"\n--- MESSAGE HISTORY ({len(message_history)} messages) ---")
            for i, msg in enumerate(message_history):
                print(f"  [{i}] {type(msg).__name__}: {str(msg)[:150]}")
            print("--- END ---\n")
            continue

        # ---- SLASH COMMANDS ----
        if prompt.strip().startswith("/"):
            skill_name = prompt.strip()[1:].lower()
            catalog = load_skills_catalog(Path(".").resolve())
            if skill_name in catalog:
                skill_body = format_skill_payload(catalog[skill_name], cwd=Path(".").resolve())
                prompt = f"I'm invoking the '{skill_name}' skill. Follow these instructions:\n\n{skill_body}"
                print(f"  \U0001f4e6 Loaded skill: {skill_name}")
            elif skill_name == "skills":
                if catalog:
                    print("\n  Available skills:")
                    for name, s in catalog.items():
                        print(f"    /{name} \u2014 {s['description']}")
                    print()
                else:
                    print("\n  No skills found in .mazdor/skills/\n")
                continue
            else:
                print(f"  \u274c Unknown skill: '{skill_name}'. Type /skills to see available ones.")
                continue

        # ---- MICROCOMPACTION ----
        est_tokens = estimate_tokens(message_history)
        if est_tokens >= TOKEN_WINDOW * COMPACT_THRESHOLD:
            before = message_history
            message_history = microcompact(message_history, keep_recent=KEEP_RECENT)
            if message_history is not before:
                new_est = estimate_tokens(message_history)
                print(f"  \U0001f5dc\ufe0f  [microcompacted: {est_tokens} \u2192 {new_est} tokens (~{new_est*100//TOKEN_WINDOW}% of window)]")

        # ---- HISTORY CAP ----
        if len(message_history) > MAX_HISTORY:
            message_history = message_history[-MAX_HISTORY:]
            print(f"  \u2702\ufe0f  [trimmed history to {MAX_HISTORY} messages]")

        print(f"  \U0001f4ca [history: {len(message_history)} messages, ~{estimate_tokens(message_history)} tokens ({estimate_tokens(message_history)*100//TOKEN_WINDOW}% of {TOKEN_WINDOW})]")

        try:
            deps = AgentDeps(cwd=Path(".").resolve())
            result = await agent.run(prompt, message_history=message_history, deps=deps)
            message_history = result.all_messages()

            log_messages(session_file, result.new_messages())
            print(f"\n{result.output}\n")

        except Exception as e:
            print(f"\n  \u274c Error: {e}")
            print(f"  Clearing history to recover.\n")
            log_error(session_file, str(e), prompt, len(message_history))
            message_history = []


if __name__ == "__main__":
    asyncio.run(main())