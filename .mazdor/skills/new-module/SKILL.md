---
name: new-module
description: Scaffold a Python module with docstrings, type hints, and a matching test file. Use when creating a new module from scratch.
---

# New Module

When the user asks to create a new Python module:

1. Create the module file with a module-level docstring explaining its purpose.
2. Add type hints to all function signatures.
3. Create a matching test file named test_<module>.py.
4. Write at least 3 test cases: happy path, edge case, and error case.
5. Run the tests: python -m unittest test_<module> -v
6. Report the results.

Keep the code simple and clean. Do NOT over-engineer.