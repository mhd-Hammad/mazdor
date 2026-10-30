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
import logging
import warnings
from dotenv import load_dotenv

load_dotenv()  # ensure .env (OPIK_ENABLED, OPIK_PROJECT) is loaded independently


def quiet_libraries() -> None:
    """Keep the terminal clean: silence noisy third-party chatter so only
    Mazdor's own styled output shows. Opik, httpx, botocore, etc. otherwise
    print INFO/deprecation notices straight to the console."""
    warnings.filterwarnings("ignore")  # hide deprecation/user warnings
    for name in (
        "opik", "opik.api_objects", "opik.configurator",
        "httpx", "httpcore", "botocore", "boto3", "urllib3",
        "openai", "litellm", "LiteLLM", "pydantic_ai", "opentelemetry",
    ):
        logging.getLogger(name).setLevel(logging.ERROR)
    # Opik also respects this env flag to reduce its own banner logging.
    os.environ.setdefault("OPIK_LOG_LEVEL", "ERROR")


quiet_libraries()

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
        print("  [!] OPIK_ENABLED but no OPIK_API_KEY - observability off.")
        return False

    # Opik reads its config from OS env vars. load_dotenv() populates os.environ
    # from .env, but make sure the names Opik expects are present so its own
    # internal client (inside OpikSpanProcessor) sees the key + workspace.
    if os.getenv("OPIK_WORKSPACE"):
        os.environ["OPIK_WORKSPACE"] = os.getenv("OPIK_WORKSPACE")
    os.environ["OPIK_API_KEY"] = os.getenv("OPIK_API_KEY")

    try:
        import opik

        project = os.getenv("OPIK_PROJECT", "mazdor")

        # Configure Opik EXPLICITLY and non-interactively (passing values means
        # no prompt). The NATIVE client delivers reliably; the OTel span-processor
        # bridge was silently dropping spans in these versions, so we use native
        # tracking (the @opik.track decorator on run_headless) instead.
        opik.configure(
            api_key=os.getenv("OPIK_API_KEY"),
            workspace=os.getenv("OPIK_WORKSPACE"),
            url_override="https://www.comet.com/opik/api",
            force=True,
            use_local=False,
        )

        _initialized = True
        print("  [*] Observability ON: traces -> Opik.")
        return True
    except Exception as e:
        print(f"  [!] Opik init failed ({str(e)[:120]}); observability off.")
        return False


def maybe_track(func):
    """Decorator: wrap `func` with Opik's @track IF observability is enabled,
    otherwise return it unchanged. Lets headless/eval code be decorated
    unconditionally without importing opik when tracing is off."""
    import os as _os
    if _os.getenv("OPIK_ENABLED", "false").lower() not in ("true", "1", "yes"):
        return func
    try:
        import opik
        return opik.track(project_name=_os.getenv("OPIK_PROJECT", "mazdor"))(func)
    except Exception:
        return func
