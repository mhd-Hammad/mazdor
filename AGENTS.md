# Mazdor Project Rules

Project-specific rules Mazdor reads every session. Add a line here whenever the
agent repeats a mistake it should have avoided. Keep it high-signal and short --
every line costs tokens on every turn. Do not duplicate the base prompt rules.



## Platform
- Shell is PowerShell. Chain commands with ; not &&.
- Windows paths use backslashes; prefer forward slashes in Python code.

## Project
- Mazdor is a coding agent built with Pydantic AI. Model is provider-agnostic
  via LLM_PROVIDER in .env (currently Bedrock / Claude Sonnet 4.6).
- Code is modular: main.py (loop), config.py, agent_setup.py, tools.py, deps.py,
  context.py (compaction), memory.py, skills.py, session.py, tui.py, lsp.py,
  executors.py (sandbox).
- Tools resolve file paths via ctx.deps.cwd. Never hardcode absolute paths.
- The bash tool runs through executors.py (local or Docker, set by SANDBOX_MODE).
- File tools are confined to the project folder by validate_path.