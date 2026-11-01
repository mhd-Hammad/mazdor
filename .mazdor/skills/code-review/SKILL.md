---
name: code-review
description: Review a Python file for bugs, style, and security issues. Use when asked to review or audit code.
---

# Code Review

When reviewing a Python file:

1. Read the file with read_file.
2. Check for these issues:
   - Missing type hints on functions
   - Missing docstrings
   - Bare except clauses (should catch specific exceptions)
   - Hardcoded values that should be constants
   - Unused imports or variables
   - Security issues (eval, exec, shell=True without validation)
3. Present findings as a table: line number, issue, severity (low/medium/high), suggestion.
4. If the file is clean, say so. Do NOT invent issues.
5. Do NOT edit the file unless the user asks.