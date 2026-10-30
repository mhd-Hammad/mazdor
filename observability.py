"""
Mazdor observability (Lesson 7) — send traces to Opik.

Turns ON Pydantic AI's OpenTelemetry instrumentation (which is otherwise unused)
and ships the resulting spans to Opik via OpikSpanProcessor. Every agent run,
model call, and tool call then shows up in the Opik dashboard with inputs,
outputs, tokens, latency, and cost.

Gated behind OPIK_ENABLED in .env. Fails gracefully: if the key is missing or
anything goes wrong, Mazdor keeps running with observability simply off.
"""

import os
from dotenv import load_dotenv

load_dotenv()  # ensure .env (OPIK_ENABLED, OPIK_PROJECT) is loaded independently

_initialized = False


def init_observability() -> bool:
    """Wire Pydantic AI OTel tracing -> Opik. Returns True if tracing is on.

    Safe to call more than once (no-ops after the first success). Never raises:
    any failure just leaves observability off so Mazdor keeps working.
    """
    global _initialized
    if _initialized:
        return True

    if os.getenv("OPIK_ENABLED", "false").lower() not in ("true", "1", "yes"):
        return False
    if not os.getenv("OPIK_API_KEY"):
        print("  ⚠️  OPIK_ENABLED but no OPIK_API_KEY — observability off.")
        return False

    try:
        from opik.integrations.otel import OpikSpanProcessor
        from opentelemetry import trace
        from opentelemetry.sdk.trace import TracerProvider
        from pydantic_ai import Agent
        from pydantic_ai.agent import InstrumentationSettings

        # Do NOT call opik.configure() — it prompts interactively. Opik reads
        # OPIK_API_KEY / OPIK_WORKSPACE straight from the environment, which are
        # already set, so we skip the prompt entirely.
        project = os.getenv("OPIK_PROJECT", "mazdor")

        # Build an OTel tracer provider that exports spans to Opik.
        provider = TracerProvider()
        try:
            sp = OpikSpanProcessor(project_name=project)
        except TypeError:
            sp = OpikSpanProcessor()  # older signature without kwargs
        provider.add_span_processor(sp)
        trace.set_tracer_provider(provider)

        # Turn ON instrumentation WITH FULL DETAIL: include_content captures the
        # actual prompts/responses, include_model_request_parameters captures the
        # model name + call params. Without these you get bare traces but no
        # LLM request/response or token spans. Route spans to our Opik provider.
        settings = InstrumentationSettings(
            tracer_provider=provider,
            include_content=True,
            include_model_request_parameters=True,
        )
        Agent.instrument_all(settings)

        _initialized = True
        print("  📊 Observability ON: traces -> Opik.")
        return True
    except Exception as e:
        print(f"  ⚠️  Opik init failed ({str(e)[:100]}); observability off.")
        return False
