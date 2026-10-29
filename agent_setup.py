"""
Mazdor agent — creates the Pydantic AI agent and wires the dynamic system prompt.
"""

from pydantic_ai import Agent, RunContext
from config import build_model, model_settings, BASE_SYSTEM_PROMPT
from deps import AgentDeps
from skills import load_skills_catalog

# Create the agent. No static system_prompt — built dynamically below.
# model_settings caps max_tokens to stay under Groq's free-tier OTPM limit.
model = build_model()
agent = Agent(model, deps_type=AgentDeps, model_settings=model_settings())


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