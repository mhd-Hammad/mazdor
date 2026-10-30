"""
Mazdor eval runner — run the benchmark, score it, print a scorecard.

Usage (from the mazdor folder):
    python -m evals.run_evals

For each task: run the agent headless in a fresh temp dir, run the check,
record pass/fail + tokens. A total-token budget aborts the run if exceeded
(runaway-cost guard). Prints a scorecard with pass rate and estimated cost.
"""

import asyncio
import sys
import tempfile
from pathlib import Path

# Allow running as `python -m evals.run_evals` from the mazdor folder.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from config import EVAL_MAX_TOKENS, PRICE_IN_PER_1M, PRICE_OUT_PER_1M
from headless import run_headless
from executors import init_executor, shutdown_executor
from config import SANDBOX_MODE
from evals.benchmark import BENCHMARK


def _cost(in_tok: int, out_tok: int) -> float:
    return in_tok / 1_000_000 * PRICE_IN_PER_1M + out_tok / 1_000_000 * PRICE_OUT_PER_1M


async def main() -> None:
    from observability import init_observability
    init_observability()  # trace eval runs to Opik if OPIK_ENABLED

    # Sandbox once around the whole run (bash tasks run isolated).
    try:
        init_executor(SANDBOX_MODE, workspace=Path("."))
    except Exception:
        init_executor("none", workspace=Path("."))

    results = []
    total_in = total_out = 0
    aborted = False

    print(f"Running {len(BENCHMARK)} tasks...\n")
    try:
        for task in BENCHMARK:
            # Fresh scratch dir per task — clean start, never touches your project.
            with tempfile.TemporaryDirectory() as tmp:
                ws = Path(tmp)
                r = await run_headless(task.prompt, cwd=ws)
                passed = False
                if r.ok:
                    try:
                        passed = bool(task.check(ws))
                    except Exception:
                        passed = False

                total_in += r.input_tokens
                total_out += r.output_tokens
                results.append((task.name, passed, r))

                mark = "PASS" if passed else "FAIL"
                extra = "" if r.ok else f"  ({r.error})"
                print(f"  [{mark}] {task.name}  "
                      f"({r.requests} calls, {r.input_tokens}+{r.output_tokens} tok){extra}")

                if total_in + total_out > EVAL_MAX_TOKENS:
                    print("\n  ⚠️  Token budget exceeded — aborting remaining tasks.")
                    aborted = True
                    break
    finally:
        shutdown_executor()

    # ---- scorecard ----
    passed_n = sum(1 for _, p, _ in results if p)
    run_n = len(results)
    cost = _cost(total_in, total_out)
    print("\n" + "=" * 48)
    print("  SCORECARD")
    print("=" * 48)
    print(f"  Passed:     {passed_n}/{run_n}"
          + (f" (of {len(BENCHMARK)}, aborted early)" if aborted else ""))
    print(f"  Tokens:     {total_in} in / {total_out} out / {total_in + total_out} total")
    print(f"  Est. cost:  ${cost:.4f}")
    print("=" * 48)


if __name__ == "__main__":
    asyncio.run(main())
