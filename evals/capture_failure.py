"""
Capture a failure as a regression case (Lesson 8).

Usage (from the mazdor folder):
    python -m evals.capture_failure "the prompt that failed" expected_file [substring]

This appends a new case to evals/regression_cases.json. After you FIX the agent,
run `python -m evals.run_evals` and the case should now PASS — and it stays in
the suite forever, so that bug can never silently return.

Example:
    python -m evals.capture_failure "Create greet.py with a greet() that returns 'hi'" greet.py greet
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from evals.regression import save_regression_case


def main() -> None:
    if len(sys.argv) < 3:
        print('Usage: python -m evals.capture_failure "<prompt>" <expected_file> [substring]')
        sys.exit(1)

    prompt = sys.argv[1]
    check_file = sys.argv[2]
    check_contains = sys.argv[3] if len(sys.argv) > 3 else ""

    # Name it from the file + a short slug of the prompt.
    slug = "".join(ch if ch.isalnum() else "_" for ch in prompt.lower())[:30]
    name = f"regression_{check_file.replace('.', '_')}_{slug}"

    save_regression_case(
        name=name,
        prompt=prompt,
        check_file=check_file,
        check_contains=check_contains,
        note="Captured from a failure; must keep passing.",
    )
    print(f"Saved regression case '{name}'.")
    print("Fix the agent, then run: python -m evals.run_evals")


if __name__ == "__main__":
    main()
