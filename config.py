"""
Mazdor configuration — all settings read from .env or set as constants.
Change the model, token budget, or behavior by editing .env. No code changes needed.
"""

import os

from dotenv import load_dotenv
from pydantic_ai.settings import ModelSettings

load_dotenv()

# ---- LLM ----
# Provider-agnostic: set LLM_PROVIDER + LLM_MODEL in .env and Mazdor builds the
# matching model. Groq users set groq + a Qwen model; Bedrock users set bedrock
# + a Claude model id. Adding a new provider = one more branch in build_model().
LLM_PROVIDER = os.getenv("LLM_PROVIDER", "groq").lower()
LLM_MODEL = os.getenv("LLM_MODEL", "qwen/qwen3.8-27b")

# Cap output tokens per request. On Groq's free tier this dodges the ~1000 OTPM
# limit (Groq reserves max_tokens up front and counts the reservation). On
# Bedrock the limits are far higher, so this is just a sane ceiling there.
MAX_OUTPUT_TOKENS = int(os.getenv("MAX_OUTPUT_TOKENS", "800"))

# ---- AWS / BEDROCK (only used when LLM_PROVIDER=bedrock) ----
AWS_REGION = os.getenv("AWS_REGION", "us-east-1")
AWS_ACCESS_KEY_ID = os.getenv("AWS_ACCESS_KEY_ID")
AWS_SECRET_ACCESS_KEY = os.getenv("AWS_SECRET_ACCESS_KEY")

# ---- SANDBOX ----
# Where the bash tool runs. "none" = directly on this machine (default, no
# isolation). "docker" = inside a sealed container so bad commands can't harm
# the host. Only the bash tool is sandboxed; the harness stays local.
SANDBOX_MODE = os.getenv("SANDBOX_MODE", "none").lower()

# ---- HEADLESS / EVALS ----
# Controls for unattended runs (no human watching). max_requests is the
# doom-loop brake (max LLM calls per task); timeout kills a hung task.
HEADLESS_MAX_REQUESTS = int(os.getenv("HEADLESS_MAX_REQUESTS", "25"))
HEADLESS_TIMEOUT_S = int(os.getenv("HEADLESS_TIMEOUT_S", "120"))
# Hard ceiling on total tokens across a whole eval run (runaway-cost guard).
EVAL_MAX_TOKENS = int(os.getenv("EVAL_MAX_TOKENS", "200000"))

# ---- OBSERVABILITY (Opik) ----
OPIK_ENABLED = os.getenv("OPIK_ENABLED", "false").lower() in ("true", "1", "yes")

# ---- MCP (Model Context Protocol) ----
# When on, Mazdor connects to the servers in .mcp.json and pools their tools
# into the agent. Off by default so the base agent never depends on it.
MCP_ENABLED = os.getenv("MCP_ENABLED", "false").lower() in ("true", "1", "yes")
# Approx Claude Sonnet pricing per 1M tokens, for cost estimates in the scorecard.
PRICE_IN_PER_1M = float(os.getenv("PRICE_IN_PER_1M", "3.0"))
PRICE_OUT_PER_1M = float(os.getenv("PRICE_OUT_PER_1M", "15.0"))


def build_model():
    """Build the LLM model from .env config, dispatching on LLM_PROVIDER."""
    if LLM_PROVIDER == "groq":
        from pydantic_ai.models.groq import GroqModel
        return GroqModel(LLM_MODEL)

    if LLM_PROVIDER == "bedrock":
        from pydantic_ai.models.bedrock import BedrockConverseModel
        from pydantic_ai.providers.bedrock import BedrockProvider
        # If the keys are set as OS environment variables (the secure way),
        # boto3 finds them automatically — we only pass the region. If someone
        # DID put keys in .env, pass them explicitly instead. Either way, the
        # secret never has to live in a project file.
        if AWS_ACCESS_KEY_ID and AWS_SECRET_ACCESS_KEY:
            provider = BedrockProvider(
                region_name=AWS_REGION,
                aws_access_key_id=AWS_ACCESS_KEY_ID,
                aws_secret_access_key=AWS_SECRET_ACCESS_KEY,
            )
        else:
            # keys come from the OS environment / boto3 default credential chain
            provider = BedrockProvider(region_name=AWS_REGION)
        return BedrockConverseModel(LLM_MODEL, provider=provider)

    raise ValueError(
        f"Unsupported LLM_PROVIDER: {LLM_PROVIDER}. Supported: groq, bedrock"
    )


def model_settings() -> ModelSettings:
    """Model settings applied to every run. Caps output tokens."""
    return ModelSettings(max_tokens=MAX_OUTPUT_TOKENS)


# ---- TOKEN BUDGET ----
TOKEN_WINDOW = int(os.getenv("TOKEN_WINDOW", "8000"))
COMPACT_THRESHOLD = 0.40        # microcompaction fires here (elide old tool outputs, no LLM)
FULL_COMPACT_THRESHOLD = 0.70   # full compaction fires here (LLM summary of old messages)
MAX_TOOL_OUTPUT_CHARS = int(os.getenv("MAX_TOOL_OUTPUT_CHARS", "4000"))

# ---- HISTORY ----
# With full compaction handling overflow, these are a loose last-resort backstop,
# not the primary mechanism. Raised from the old Groq-8K values (8 / 6).
MAX_HISTORY = int(os.getenv("MAX_HISTORY", "60"))
KEEP_RECENT = int(os.getenv("KEEP_RECENT", "20"))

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