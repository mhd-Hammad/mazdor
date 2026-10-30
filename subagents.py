"""
Mazdor subagents / parallel fan-out (Lesson 5).

The `agent(prompts=[...])` tool spawns N read-only EXPLORE children concurrently.
Each child investigates one scoped question in its OWN context and returns a
compressed report. The parent only ever sees the reports — the children's search
noise never pollutes the parent's window. That is the whole point: subagents are
context engineering.

Design (faithful to the lesson, adapted to Mazdor):
  - Children run a SEPARATE read-only agent (explore_agent): it can read files,
    search the web, and fetch pages — NO write/edit/bash (can't change anything),
    NO agent tool (can't recurse), NO ask_user (would deadlock the fan-out).
  - A Semaphore caps how many run at once so a fan-out doesn't blow the provider
    rate limit (critical on paid Bedrock).
  - Each report is truncated to a shared byte budget so the aggregate stays small.
  - Communication is trivial: parent sends a prompt string, child returns a
    report string. No shared state, no coordination (children never talk to
    each other).
"""

import asyncio
from pathlib import Path

from pydantic_ai import Agent, RunContext

from config import build_model, model_settings
from deps import AgentDeps
from context import truncate_output
from tools import read_file as _read_file_impl  # reuse the same implementation
from web import fetch_url, search_web

# How many children may run at once (rate-limit guard). Small for paid Bedrock.
SUBAGENT_MAX_PARALLEL = 3
# Max children per fan-out call (deterministic guard against a huge request).
SUBAGENT_MAX_CHILDREN = 6
# Shared byte budget for all reports combined.
SUBAGENT_RESULT_MAX_BYTES = 12000

_EXPLORE_PROMPT = (
    "You are the explore subagent: a READ-ONLY investigator spawned to answer ONE "
    "scoped question about the codebase or the web, then report back. You never "
    "change anything. You can read files, search the web, and fetch pages. Your "
    "FINAL message IS your report — nothing else you do reaches the caller, so make "
    "that last message the whole deliverable: a tight summary of what you found, "
    "with exact file paths / URLs. Be concise."
)

# A separate, read-only agent for children. Same model, narrowed toolset.
explore_agent = Agent(
    build_model(),
    deps_type=AgentDeps,
    model_settings=model_settings(),
    system_prompt=_EXPLORE_PROMPT,
)


@explore_agent.tool
def read_file(ctx: RunContext[AgentDeps], path: str) -> str:
    """Read a file's contents."""
    return _read_file_impl(ctx, path)


@explore_agent.tool
def web_search(ctx: RunContext[AgentDeps], query: str) -> str:
    """Search the web; returns ranked title/url/snippet results."""
    ctx.deps.emit(f"[child] web_search(query='{query}')")
    return truncate_output(search_web(query))


@explore_agent.tool
def web_fetch(ctx: RunContext[AgentDeps], url: str) -> str:
    """Fetch a web page's readable text."""
    ctx.deps.emit(f"[child] web_fetch(url='{url}')")
    return truncate_output(fetch_url(url))


_semaphore = asyncio.Semaphore(SUBAGENT_MAX_PARALLEL)


async def _run_child(prompt: str, cwd: Path, index: int, max_bytes: int) -> str:
    """Run ONE explore child under the concurrency semaphore. Read-only deps.
    Returns the child's report (truncated), or a note if it produced nothing."""
    child_deps = AgentDeps(cwd=cwd, emit=lambda m: None)  # silent, read-only
    async with _semaphore:
        try:
            result = await explore_agent.run(prompt, deps=child_deps)
            report = (result.output or "").strip()
        except Exception as e:
            return f"[subagent {index}] failed: {str(e)[:120]}"
    if not report:
        return f"[subagent {index}] produced no usable report."
    if len(report) > max_bytes:
        report = report[:max_bytes] + "\n[...report truncated...]"
    return report


async def fan_out(prompts: list[str], cwd: Path) -> str:
    """Spawn N explore children CONCURRENTLY (bounded by the semaphore) and fold
    their reports into one aggregate for the parent to synthesize."""
    prompts = [p for p in prompts if p and p.strip()][:SUBAGENT_MAX_CHILDREN]
    if not prompts:
        return "Error: no prompts provided to the agent tool."

    per_child = max(1000, SUBAGENT_RESULT_MAX_BYTES // len(prompts))
    reports = await asyncio.gather(*(
        _run_child(p, cwd, i, per_child) for i, p in enumerate(prompts, start=1)
    ))

    sections = [f"### Subagent {i} report\nTask: {p}\n\n{r}"
                for i, (p, r) in enumerate(zip(prompts, reports), start=1)]
    footer = (
        "\n\n---\nSYNTHESIS: Compile the subagent reports above into ONE coherent "
        "answer for the user. Use prose and an ASCII diagram if helpful."
    )
    return "\n\n".join(sections) + footer
