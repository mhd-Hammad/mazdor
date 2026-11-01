---
name: test-file
description: Generate unittest tests for an existing Python file. Use when asked to add or write tests for a file.
---

# Test File Generator

When the user asks to generate tests for a file:

1. Read the target file with read_file.
2. Identify all public functions and classes.
3. Create test_<filename>.py with unittest.TestCase classes.
4. For each function, write tests covering:
   - Normal input (happy path)
   - Edge cases (empty input, zero, None where applicable)
   - Error cases (invalid input that should raise exceptions)
5. Run the tests: python -m unittest test_<filename> -v
6. Report results. Fix any failing tests.

Use unittest (standard library). Do NOT install pytest.