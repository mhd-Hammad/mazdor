# Mazdor Project Rules

Project-specific rules Mazdor reads every session. Add a line here whenever the
agent repeats a mistake it should have avoided. Keep it high-signal and short --
every line costs tokens on every turn. Do not duplicate the base prompt rules.



## Platform
- Shell is PowerShell. Chain commands with ; not &&.
- Windows paths use backslashes; prefer forward slashes in Python code.

## Project
- Mazdor is a coding agent built with Pydantic AI (Groq + Qwen).
- The whole agent currently lives in a single file: main.py.
- Tools resolve file paths via ctx.deps.cwd. Never hardcode absolute paths.