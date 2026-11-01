"""
Mazdor MCP client layer (host-side).

Mazdor is the HOST. This module is the CLIENT layer: it reads .mcp.json, and for
each server entry builds ONE MCPToolset (= one client / one connection to one
server). Each toolset, once connected, auto-discovers that server's tools and
exposes them to the Pydantic AI agent alongside Mazdor's own tools.

We do NOT build MCP servers — we connect to existing ones (e.g. `uvx
mcp-server-fetch`). Two transports are supported from config:
  - stdio  : entry has "command" + "args"  -> launch the server as a subprocess
  - http   : entry has "url"               -> connect to a remote server

Gated by MCP_ENABLED. Fails gracefully: no config / bad entry -> that server is
skipped and Mazdor runs normally.
"""

import json
from pathlib import Path

MCP_CONFIG_FILE = "mcp"  # resolved as .mcp.json in the project root


def load_mcp_toolsets(cwd: Path) -> list:
    """Read .mcp.json and return one MCPToolset per configured server.

    stdio entry:  {"command": "uvx", "args": [...], "env": {...}}
    http entry:   {"url": "https://.../mcp", "headers": {...}}

    Returns [] if MCP is unavailable, the config is missing, or nothing valid
    is configured — so the caller can always safely attach the (possibly empty)
    list to the agent.
    """
    config_path = cwd / ".mcp.json"
    if not config_path.exists():
        return []

    try:
        from pydantic_ai.mcp import MCPToolset, StdioTransport, StreamableHttpTransport
    except Exception:
        return []  # MCP support not installed — skip silently

    try:
        data = json.loads(config_path.read_text(encoding="utf-8"))
    except Exception as e:
        print(f"  [!] Could not parse .mcp.json ({str(e)[:80]}); MCP off.")
        return []

    servers = data.get("mcpServers", {})
    toolsets = []
    for name, cfg in servers.items():
        try:
            if "command" in cfg:
                transport = StdioTransport(
                    command=cfg["command"],
                    args=cfg.get("args", []),
                    env=cfg.get("env") or None,
                    cwd=cfg.get("cwd") or None,
                )
            elif "url" in cfg:
                transport = StreamableHttpTransport(
                    url=cfg["url"],
                    headers=cfg.get("headers") or None,
                )
            else:
                print(f"  [!] MCP server '{name}' has neither command nor url; skipped.")
                continue

            toolsets.append(MCPToolset(client=transport, id=name))
        except Exception as e:
            print(f"  [!] MCP server '{name}' failed to configure ({str(e)[:80]}); skipped.")

    return toolsets
