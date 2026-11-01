# Mazdor

A coding agent built from scratch in Python, as a learning project.

Mazdor is a terminal coding agent — you give it a task, it plans, reads/writes/edits
files, runs shell commands, searches the web, and reports back. It was built lesson by
lesson following the open-source course *Building a Coding Agent From Scratch* (Decoding
AI), as a way to actually understand how tools like Claude Code work under the hood by
rebuilding the ideas myself rather than just using them.

**Built deliberately low-level.** The whole point was to learn how an agent works from
the ground up — the loop, context management, sandboxing, subagents, evals — by writing
them myself with plain Python (`asyncio`, `subprocess`) instead of leaning on a
high-level multi-agent framework. Pydantic AI is used only as a thin, model-agnostic
layer over the LLM; everything around it (the harness) is hand-built so the mechanics are
visible, not hidden behind abstractions.

This README is honest about what's real, what was skipped, the choices made at each
stage, and the alternatives that existed.

---

## What it is (and isn't)

- **Is:** a working, local coding agent with sandboxing, memory, context management,
  web access, subagents, evaluation, and observability.
- **Isn't:** production software. It's a learning artifact. Some pieces are the "80/20"
  version of what a real agent does, and one lesson (remote deployment) was deliberately
  left as concept-only. Those choices are called out below.

The name "Mazdor" (مزدور) means "worker/laborer" — fitting for an agent that does the
grunt work.

---

## Quick start

```bash
# 1. create + activate a virtualenv, then install deps (pydantic-ai, rich,
#    prompt_toolkit, boto3, ddgs, beautifulsoup4, opik)
# 2. set your model credentials (see Configuration below)
python main.py
```

Then just talk to it:
```
🔨 > create a fibonacci function in fib.py and test it
```

---

## The stack (and why)

| Choice | What | Why this one |
|---|---|---|
| **Pydantic AI** | thin LLM layer | A minimal, typed, model-agnostic wrapper over the LLM — *not* a multi-agent framework. Everything around it (loop, tools, context, subagents) is hand-built. Deliberately avoided heavy frameworks like LangChain so the mechanics stay visible. |
| **Any model (Groq used here)** | the model | The config is **provider-agnostic**: `build_model()` dispatches on `LLM_PROVIDER`, so you set the provider + model name in `.env` and it works. Groq (free tier) is the default example; adding another provider is one more branch in `build_model()`. |
| **Rich + prompt_toolkit** | the TUI | Rich for styled output, prompt_toolkit for input + live steering. |
| **Docker** | the sandbox | Local, already installed. Modal (remote) was left for later. |
| **Opik** | observability | Free, open-source tracing/dashboard. |
| **DuckDuckGo (ddgs)** | web search | No API key needed — chosen over Tavily/LangSearch to avoid another signup for a learning project. |

---

## How it's built — file by file

```
main.py          the event loop: read input, run the agent, steer mid-turn
config.py        all settings, read from .env; provider-agnostic build_model()
agent_setup.py   builds the agent + assembles the dynamic system prompt each turn
deps.py          AgentDeps — the "backpack" every tool receives (cwd, emit, permission)
tools.py         the agent's 9 tools (read/write/edit/bash/todo/skill/web_search/web_fetch/spawn_agents)
executors.py     the sandbox "seam": Local vs Docker command execution
context.py       token estimation + micro/full compaction
memory.py        MEMORY.md session summaries + compression
skills.py        loadable skill workflows (3-tier progressive disclosure)
session.py       JSONL logging of every turn (the "black box")
tui.py           Rich output + prompt_toolkit input + themes
lsp.py           py_compile feedback after .py edits
web.py           web_search (DuckDuckGo) + web_fetch
subagents.py     parallel fan-out to read-only explore children
headless.py      run one task unattended (no TUI) — foundation for evals
observability.py Opik tracing + library-noise suppression
mcp_client.py    MCP client: connect to external MCP servers, pool their tools
evals/           benchmark, regression suite, and the eval runner
.mcp.json.example  template for your MCP servers (copy to .mcp.json, gitignored)
```

---

## MCP support (connecting to external tools)

Mazdor is an **MCP host**: it can connect to external **MCP (Model Context
Protocol) servers** and pool their tools into the agent alongside its own. MCP is
"USB for agents" — any MCP-compatible server plugs into any MCP-compatible agent
through one standard protocol.

- **What's built:** the **client** layer (`mcp_client.py`). It reads `.mcp.json`,
  builds one client (`MCPToolset`) per server, discovers each server's tools, and
  hands them to the agent. Lifecycle (connect on start, close on exit) is managed
  in `main.py`. Gated by `MCP_ENABLED`; off = the base agent is unaffected.
- **What's NOT built:** MCP servers. We *connect to* existing ones, we don't write
  them. (One tiny exception avoided on purpose — no test server either; tested
  against a real published server.)
- **Transports:** `stdio` (launch a server as a subprocess — the common case) and
  `http` (connect to a remote server) are both supported from config. The client is
  launcher-agnostic: `command` can be `uvx`, `npx`, `python`, `docker`, anything.
- **Roles (the mental model):** *host* = Mazdor (the app); *client* = one connection
  per server (built here); *server* = the external tool provider (not built). One
  client per server; a server bundles many tools.

Config lives in `.mcp.json` (standard `mcpServers` shape, same as Claude Desktop /
Cursor / Kiro). It's **personal config and gitignored** (it names *your* servers and
may hold secrets) — copy `.mcp.json.example` to `.mcp.json` and list whatever servers
you want. The client is generic: it connects to whatever you put there.

```json
{
  "mcpServers": {
    "knowledge-base": { "command": "uvx", "args": ["sqlite-kb-mcp"] },
    "filesystem":     { "command": "npx", "args": ["-y", "@modelcontextprotocol/server-filesystem", "."] },
    "remote-server":  { "url": "https://your-server/mcp", "headers": { "Authorization": "Bearer <token>" } }
  }
}
```

**Tested end-to-end** against a published knowledge-base MCP server
([`sqlite-kb-mcp`](https://pypi.org/project/sqlite-kb-mcp/)): Mazdor connected,
discovered its tools, added a document, and searched for it — all through MCP.

---

## The tools (and what's sandboxed)

Mazdor's agent has 9 tools. Only `bash` is isolated in Docker; file tools run on the real
filesystem but are path-confined to the project. Read-only tools need no isolation.

| Tool | What it does | Runs in Docker sandbox? |
|---|---|---|
| `bash` | run a shell command | **Yes** — isolated in a container (destructive commands hit the container, not your machine). Also gated by a dangerous-command blocklist + permission prompt. |
| `write_file` | create/overwrite a file | No — real filesystem, but **confined to the project** by `validate_path` |
| `edit_file` | exact-string replace in a file | No — real filesystem, **project-confined** |
| `read_file` | read a file | No — reads allowed **anywhere** (low risk) |
| `web_search` | DuckDuckGo search | No — read-only, no sandbox needed |
| `web_fetch` | fetch a web page's text | No — read-only |
| `todo_write` | update the task plan | No — in-memory, no filesystem touch |
| `skill` | load a skill workflow | No — reads a local SKILL.md |
| `spawn_agents` | parallel fan-out to read-only explore subagents | No — children are read-only (can't write/bash) |

**The rule:** sandbox what's dangerous (`bash`), confine what writes (file tools),
leave read-only tools open. The isolation is a swappable "seam" (`executors.py`) — the
`bash` tool calls `get_executor().run(...)` and never knows whether that's local or Docker.

---

## The journey, stage by stage

Each stage lists **what I built**, the **choice I made**, and the **options I had**.

### 1. The agent loop & system design
- **Built:** a modular harness — the agent loop separate from the serving layer (TUI).
  This clean split is what later made headless mode and evals easy.
- **Choice:** keep the agent (`agent_setup.py`) independent of the TUI (`main.py`), wired
  together only through `AgentDeps`.
- **Learned:** the harness, not the model, is what makes an agent good. The same model
  behaves very differently depending on the tools, prompt, and context you feed it.

### 2. Tools, steering & permissions
- **Built:** the core tools; a dangerous-command blocklist with a permission prompt; and
  **live steering** — typing to redirect the agent mid-turn, implemented as two concurrent
  `asyncio` tasks (the agent run + an input listener).
- **Choice:** concurrency via plain `asyncio` tasks + an enqueue channel, not a framework.
- **Learned:** interactive input and the agent loop must run concurrently, or the terminal
  freezes and steering is impossible. (This bug was real and took a rewrite to fix.)

### 3. Sandboxing
- **Built:** an **executor seam** (`executors.py`). The `bash` tool calls
  `get_executor().run(...)` and never knows *where* the command runs. `LocalExecutor`
  runs on the host; `DockerExecutor` runs inside a `sleep infinity` container with the
  project bind-mounted.
- **Choice:** sandbox only `bash` (the real danger). File tools stay local but are
  **path-confined** (`validate_path`) so they can't escape the project. Reads are allowed
  anywhere (low risk); writes are fenced.
- **Options I had:** sandbox everything (but then edits live in a throwaway container and
  need git/PR to retrieve — overkill for local); or no sandbox at all (unsafe).
- **Learned:** isolate only what's dangerous; keep control of everything else. Docker also
  solves "works on my machine" by shipping the whole environment, not just the code.

### 4. Context engineering
- **Built:** a dynamic system prompt (base + AGENTS.md + MEMORY.md + skills), **skills**
  (progressive disclosure), **microcompaction** (elide old tool outputs) and **full
  compaction** (LLM-summarize old history into `[summary, *tail]`, snapped to a safe
  tool-call boundary), **MEMORY.md compression** (merge/dedupe contradictory notes), and a
  lightweight **LSP** (`py_compile` after `.py` edits).
- **Choice:** `py_compile` instead of a real language server (Pyright/ty) — the 80/20
  version: catches syntax errors for ~10 lines of code, no background server. The seam is
  there to upgrade later.
- **Learned:** the harness owns the context window. Compaction isn't optional on a budget —
  a full window degrades the model (and costs money) long before any hard limit.

### 5. Subagents (parallel fan-out)
- **Built:** `spawn_agents(prompts=[...])` — spawns N **read-only explore** children
  concurrently (bounded by a semaphore), each returns a compressed report, the parent
  synthesizes them.
- **Choice:** read-only, in-harness children. Read-only avoids parallel write collisions
  and deadlocks; in-harness (same process, `asyncio.gather`) is cheap and needs no extra
  infra.
- **Options I had:** full-power children (need per-child isolation so parallel writes don't
  collide); or tmux/CLI separate-process children (a real OS boundary, but needs WSL on
  Windows and is heavier).
- **Learned:** subagents *are* context engineering — a child can burn tens of thousands of
  tokens exploring and hand back a 1-2k summary, keeping the parent's window clean.
  Communication is trivial (prompt in, report string out) — no framework needed.

### 6. Remote agents — **concept only (deferred)**
- **Built:** the **headless** foundation (`headless.py`) — run one task with no TUI, bypass
  permissions, with `max_requests`/timeout guards. This is Step 1 of the lesson.
- **Not built:** Modal cloud deployment, cron/webhook triggers, remote sandboxes, PR output.
- **Choice:** deferred — it needs a Modal account and cloud infra, which pulls the project
  away from being a clean local agent. The executor seam is ready for a `ModalExecutor` if
  I ever add it.
- **Learned:** the pattern is "separate who triggers from where it runs." Headless + the
  seam are the hooks; the rest is infrastructure.

### 7. Evals & observability
- **Built:** an **eval harness** — a benchmark of tasks with deterministic checks, run
  headless in fresh temp dirs, scored into a scorecard with token/cost tracking and a
  budget cap. Plus **Opik** observability — traces, tokens, latency, cost, and pass/fail
  quality scores in a dashboard.
- **Choice:** deterministic checks (file exists / function returns X) over LLM-as-judge for
  the starter benchmark — objective and cheap. Opik via its native `@track` (the
  OpenTelemetry bridge silently dropped spans in these versions).
- **Learned:** observability ("what happened") and evaluation ("was it good") are different
  and complementary. And bigger models aren't automatically better — you need evals to know
  which model is worth the cost.

### 8. Regression suite
- **Built:** `capture_failure.py` turns a failed case into a permanent test
  (`regression_cases.json`); the runner runs benchmark + regression suites and flags any
  regression.
- **Choice:** store cases as data (JSON) so new ones are added without editing code.
- **Learned:** failures are free test cases. Observability feeds the regression suite — you
  catch a failure in traces, turn it into a test, fix it, and it can never silently return.

---

## Configuration

All settings live in `.env` (gitignored — no secrets are committed).

```ini
# Model — provider-agnostic. Set the provider + model name; build_model()
# dispatches on LLM_PROVIDER. Adding a new provider = one more branch there.
LLM_PROVIDER=groq
LLM_MODEL=qwen/qwen3-32b

# Token budget / compaction
TOKEN_WINDOW=8000
MAX_OUTPUT_TOKENS=800

# Sandbox: "none" (host) or "docker" (isolated container)
SANDBOX_MODE=docker

# MCP — connect to the servers listed in .mcp.json (optional)
MCP_ENABLED=true

# Observability (optional)
OPIK_ENABLED=true
OPIK_PROJECT=mazdor

# Theme: dark | light | hacker
MAZDOR_THEME=hacker
```

**Credentials** (the model provider's API key, and the Opik key) are read from OS
environment variables or `.env`. They are never committed — `.env` is gitignored.

---

## Running the pieces

```bash
python main.py                        # interactive TUI
python -m evals.run_evals             # run the benchmark + regression suite
python -m evals.capture_failure "<prompt>" <expected_file> [substring]   # add a regression test
```

---

## Honest limitations

- **It's a learning project**, not hardened software. Expect rough edges.
- **LSP is syntax-only** (`py_compile`) — no type checking.
- **Web search is unofficial** (DuckDuckGo via `ddgs`) — can rate-limit or break.
- **Remote/Modal deployment is not built** — concept understood, implementation deferred.
- **The benchmark is small** — a handful of deterministic tasks, not a serious eval set.
- **Token budget matters** — on a free tier the per-minute rate limit is the real
  constraint; on a paid provider it's cost. Compaction and the `max_requests`/budget
  guards exist to keep usage in check either way.

---

## What I set out to learn (and did)

To stop treating coding agents as magic. By rebuilding the ideas — the loop, sandboxing,
context engineering, subagents, evals, observability — I now understand *why* each piece
exists and what breaks without it. The biggest takeaway: a capable agent is mostly good
*engineering around* the model (context, tools, safety, feedback loops), not the model itself.
