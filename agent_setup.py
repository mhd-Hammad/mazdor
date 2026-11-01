"""
Mazdor agent — creates the Pydantic AI agent and wires the dynamic system prompt.
"""

from pathlib import Path

from pydantic_ai import Agent, RunContext
from config import build_model, model_settings, BASE_SYSTEM_PROMPT, MCP_ENABLED
from deps import AgentDeps
from skills import load_skills_catalog


def _mcp_toolsets() -> list:
    """Load MCP server toolsets if MCP_ENABLED, else none. Never raises."""
    if not MCP_ENABLED:
        return []
    try:
        from mcp_client import load_mcp_toolsets
        return load_mcp_toolsets(Path(".").resolve())
    except Exception as e:
        print(f"  [!] MCP load failed ({str(e)[:80]}); continuing without it.")
        return []


# Create the agent. No static system_prompt — built dynamically below.
# MCP server toolsets (if any) pool their tools in alongside Mazdor's own.
model = build_model()
agent = Agent(
    model,
    deps_type=AgentDeps,
    model_settings=model_settings(),
    toolsets=_mcp_toolsets(),
)


@agent.instructions
def system_prompt(ctx: RunContext[AgentDeps]) -> str:
    """Assemble the system prompt fresh every turn.
    Loads: base prompt + AGENTS.md + MEMORY.md + skills catalog.
    """
    prompt = BASE_SYSTEM_PROMPT

    # LAYER 3a: AGENTS.md (hand-written project rules).
    agents_md = ctx.deps.cwd / "AGENTS.md"
    if agents_md.exists():
        try:
            rules = agents_md.read_text(encoding="utf-8").strip()
            if rules:
                prompt += f"\n\n# From AGENTS.md\n{rules}"
        except Exception:
            pass

    # LAYER 3b: .mazdor/MEMORY.md (auto-extracted session summaries).
    memory_md = ctx.deps.cwd / ".mazdor" / "MEMORY.md"
    if memory_md.exists():
        try:
            memories = memory_md.read_text(encoding="utf-8").strip()
            if memories:
                prompt += f"\n\n# From .mazdor/MEMORY.md\n{memories}"
        except Exception:
            pass

    # LAYER 3c: Skills catalog (tier 1 — one-line descriptions).
    catalog = load_skills_catalog(ctx.deps.cwd)
    if catalog:
        lines = [f"- /{name}: {s['description']}" for name, s in catalog.items()]
        prompt += "\n\n# Available Skills (type /name to invoke)\n" + "\n".join(lines)

    return prompt