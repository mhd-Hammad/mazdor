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

from observability import quiet_libraries
quiet_libraries()  # keep the scorecard output clean of library chatter

from config import EVAL_MAX_TOKENS, PRICE_IN_PER_1M, PRICE_OUT_PER_1M
from headless import run_headless
from executors import init_executor, shutdown_executor
from config import SANDBOX_MODE
from evals.benchmark import BENCHMARK
from evals.regression import load_regression_cases

from observability import maybe_track


def _cost(in_tok: int, out_tok: int) -> float:
    return in_tok / 1_000_000 * PRICE_IN_PER_1M + out_tok / 1_000_000 * PRICE_OUT_PER_1M


def _log_score(name: str, passed: bool) -> None:
    """Attach a pass/fail feedback score to the current Opik trace, so the
    dashboard's Quality panel shows benchmark success over time. No-op if
    observability is off or anything fails."""
    try:
        from opik import opik_context
        opik_context.update_current_trace(
            feedback_scores=[{"name": "passed", "value": 1.0 if passed else 0.0}]
        )
    except Exception:
        pass


@maybe_track
async def _run_eval_task(task) -> dict:
    """Run one benchmark task in a fresh scratch dir, check it, and log the
    pass/fail score to this trace. Returns the metrics for the scorecard."""
    with tempfile.TemporaryDirectory() as tmp:
        ws = Path(tmp)
        r = await run_headless(task.prompt, cwd=ws)
        passed = False
        if r.ok:
            try:
                passed = bool(task.check(ws))
            except Exception:
                passed = False
    _log_score(task.name, passed)
    return {
        "name": task.name, "passed": passed,
        "in": r.input_tokens, "out": r.output_tokens,
        "requests": r.requests, "ok": r.ok, "error": r.error,
    }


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

    # Benchmark (capability) + regression (bugs that must stay fixed) suites.
    regression_cases = load_regression_cases()
    suites = [("benchmark", BENCHMARK), ("regression", regression_cases)]
    total_tasks = len(BENCHMARK) + len(regression_cases)

    print(f"Running {len(BENCHMARK)} benchmark + {len(regression_cases)} regression tasks...\n")
    try:
        for suite_name, tasks in suites:
            if not tasks:
                continue
            print(f"  -- {suite_name} --")
            for task in tasks:
                m = await _run_eval_task(task)
                m["suite"] = suite_name
                total_in += m["in"]
                total_out += m["out"]
                results.append(m)

                mark = "PASS" if m["passed"] else "FAIL"
                extra = "" if m["ok"] else f"  ({m['error']})"
                print(f"  [{mark}] {m['name']}  "
                      f"({m['requests']} calls, {m['in']}+{m['out']} tok){extra}")

                if total_in + total_out > EVAL_MAX_TOKENS:
                    print("\n  [!] Token budget exceeded - aborting remaining tasks.")
                    aborted = True
                    break
            if aborted:
                break
    finally:
        shutdown_executor()

    # ---- scorecard ----
    passed_n = sum(1 for m in results if m["passed"])
    run_n = len(results)
    reg = [m for m in results if m["suite"] == "regression"]
    reg_passed = sum(1 for m in reg if m["passed"])
    cost = _cost(total_in, total_out)
    print("\n" + "=" * 48)
    print("  SCORECARD")
    print("=" * 48)
    print(f"  Passed:      {passed_n}/{run_n}"
          + ("  (aborted early)" if aborted else ""))
    if reg:
        flag = "" if reg_passed == len(reg) else "  <-- REGRESSION FAILURE!"
        print(f"  Regression:  {reg_passed}/{len(reg)}{flag}")
    print(f"  Tokens:      {total_in} in / {total_out} out / {total_in + total_out} total")
    print(f"  Est. cost:   ${cost:.4f}")
    print("=" * 48)


if __name__ == "__main__":
    asyncio.run(main())
