"""MCP client: connect to the servers in .mcp.json and expose their tools."""

import json
from pathlib import Path


def load_mcp_toolsets(cwd: Path) -> list:
    """Build one MCPToolset per server in .mcp.json (stdio or http).

    Returns [] if MCP is unavailable or nothing valid is configured, so the
    caller can always attach the result to the agent safely.
    """
    config_path = cwd / ".mcp.json"
    if not config_path.exists():
        return []

    try:
        from pydantic_ai.mcp import MCPToolset, StdioTransport, StreamableHttpTransport
    except Exception:
        return []

    try:
        data = json.loads(config_path.read_text(encoding="utf-8"))
    except Exception as e:
        print(f"  [!] Could not parse .mcp.json ({str(e)[:80]}); MCP off.")
        return []

    toolsets = []
    for name, cfg in data.get("mcpServers", {}).items():
        try:
            if "command" in cfg:  # stdio: launch the server as a subprocess
                transport = StdioTransport(
                    command=cfg["command"],
                    args=cfg.get("args", []),
                    env=cfg.get("env") or None,
                    cwd=cfg.get("cwd") or None,
                )
            elif "url" in cfg:  # http: connect to a remote server
                transport = StreamableHttpTransport(
                    url=cfg["url"],
                    headers=cfg.get("headers") or None,
                )
            else:
                print(f"  [!] MCP server '{name}' has no command or url; skipped.")
                continue
            toolsets.append(MCPToolset(client=transport, id=name))
        except Exception as e:
            print(f"  [!] MCP server '{name}' failed ({str(e)[:80]}); skipped.")

    return toolsets
