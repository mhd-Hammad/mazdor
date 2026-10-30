"""
Mazdor headless runner (Lesson 6 Step 1 / Lesson 7 foundation).

Runs the SAME agent as the TUI, but with no human: one task in, one result
out, no interactive loop. This is what the eval harness drives.

Safety is layered because nobody is watching:
  - auto-deny dangerous commands (the deny-by-default AgentDeps handler)
  - max_requests cap  -> no doom loop (can't make infinite LLM calls)
  - timeout           -> no hang (a stuck task is killed and marked failed)
  - Docker sandbox    -> destructive bash hits the container, not the host
                         (set SANDBOX_MODE=docker; init happens here)
"""

import asyncio
from dataclasses import dataclass
from pathlib import Path

from pydantic_ai.usage import UsageLimits

from config import SANDBOX_MODE, HEADLESS_MAX_REQUESTS, HEADLESS_TIMEOUT_S
from deps import AgentDeps
from agent_setup import agent
import tools  # noqa: F401  (registers the tools on the agent)
from executors import init_executor, shutdown_executor
from observability import maybe_track


@dataclass
class HeadlessResult:
    """What one headless task produced — the answer plus control/cost metrics."""
    task: str
    output: str
    ok: bool
    input_tokens: int = 0
    output_tokens: int = 0
    requests: int = 0
    error: str | None = None


def _silent_emit(msg: str) -> None:
    """No TUI in headless — swallow tool events (or log them elsewhere)."""
    return None


@maybe_track
async def run_headless(
    task: str,
    *,
    cwd: Path | None = None,
    max_requests: int | None = None,
    timeout_s: int | None = None,
) -> HeadlessResult:
    """Run the agent on ONE task unattended and return a HeadlessResult.

    - Permissions: dangerous commands auto-DENIED (AgentDeps default handler).
    - max_requests: hard cap on LLM calls for this task (doom-loop brake).
    - timeout_s: wall-clock limit for this task (hang guard).
    Does NOT manage the sandbox lifecycle itself — the caller inits/teardowns
    once around a whole batch (see run_headless_batch).
    """
    cwd = (cwd or Path(".")).resolve()
    max_requests = max_requests or HEADLESS_MAX_REQUESTS
    timeout_s = timeout_s or HEADLESS_TIMEOUT_S

    deps = AgentDeps(cwd=cwd, emit=_silent_emit)  # ask_permission defaults to deny

    try:
        result = await asyncio.wait_for(
            agent.run(task, deps=deps, usage_limits=UsageLimits(request_limit=max_requests)),
            timeout=timeout_s,
        )
    except asyncio.TimeoutError:
        return HeadlessResult(task=task, output="", ok=False,
                              error=f"timed out after {timeout_s}s")
    except Exception as e:
        return HeadlessResult(task=task, output="", ok=False, error=str(e)[:200])

    usage = result.usage() if callable(result.usage) else result.usage
    return HeadlessResult(
        task=task,
        output=result.output or "",
        ok=True,
        input_tokens=usage.input_tokens or 0,
        output_tokens=usage.output_tokens or 0,
        requests=usage.requests or 0,
    )


async def run_headless_batch(tasks: list[str], *, cwd: Path | None = None) -> list[HeadlessResult]:
    """Run many tasks sequentially, starting/stopping the sandbox once around
    the whole batch. Used by the eval harness."""
    cwd = (cwd or Path(".")).resolve()
    try:
        init_executor(SANDBOX_MODE, workspace=cwd)
    except Exception:
        init_executor("none", workspace=cwd)  # fall back to local if docker is down

    results: list[HeadlessResult] = []
    try:
        for task in tasks:
            results.append(await run_headless(task, cwd=cwd))
    finally:
        shutdown_executor()
    return results
