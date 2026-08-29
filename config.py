"""
Mazdor configuration — all settings read from .env or set as constants.
Change the model, token budget, or behavior by editing .env. No code changes needed.
"""

import os
from dotenv import load_dotenv
from pydantic_ai.models.groq import GroqModel

load_dotenv()

# ---- LLM ----
LLM_PROVIDER = os.getenv("LLM_PROVIDER", "groq")
LLM_MODEL = os.getenv("LLM_MODEL", "qwen/qwen3.6-27b")


def build_model():
    """Build the LLM model from .env config."""
    if LLM_PROVIDER == "groq":
        return GroqModel(LLM_MODEL)
    else:
        raise ValueError(f"Unsupported LLM_PROVIDER: {LLM_PROVIDER}. Supported: groq")


# ---- TOKEN BUDGET ----
TOKEN_WINDOW = int(os.getenv("TOKEN_WINDOW", "8000"))
COMPACT_THRESHOLD = 0.40
MAX_TOOL_OUTPUT_CHARS = int(os.getenv("MAX_TOOL_OUTPUT_CHARS", "4000"))

# ---- HISTORY ----
MAX_HISTORY = 8
KEEP_RECENT = 6

# ---- SKILLS ----
SKILLS_DIR = ".mazdor/skills"

# ---- SYSTEM PROMPT ----
BASE_SYSTEM_PROMPT = (
    "You are Mazdor, a coding agent running on Windows.\n"
    "You help users write, read, edit, and run code.\n\n"
    "Rules:\n"
    "- Use WINDOWS commands: dir (not ls), type (not cat), del (not rm)\n"
    "- Keep responses short and to the point\n"
    "- Only read files when necessary for the task\n"
    "- When editing code, use edit_file for small changes, write_file only for new files\n"
    "- For multi-step tasks, use todo_write first to create a plan, then work through it\n"
    "- Update the plan with todo_write as you complete steps\n"
    "- If a previous turn hit a token limit, the harness clears your message history.\n"
    "  You lose all context from that session. This is automatic \u2014 not something you control.\n"
    "  If the user seems confused, explain that the system had to reset due to a token limit.\n"
)

# ---- DANGEROUS COMMANDS ----
DANGEROUS_PATTERNS = [
    "del ", "del/", "rmdir", "rm ", "rm -",
    "format", "diskpart",
    "shutdown", "restart",
    "reg ", "regedit",
    "net user", "net localgroup",
    "takeown", "icacls",
    "powershell -enc", "iex(",
    "curl | bash", "wget | bash",
    "> nul", "2>nul",
    "taskkill",
]


def is_dangerous(command: str) -> bool:
    """Check if a command matches any dangerous pattern."""
    cmd_lower = command.lower()
    return any(pattern in cmd_lower for pattern in DANGEROUS_PATTERNS)