import json
from dataclasses import dataclass
from pathlib import Path


"""MCP 配置读取

MCP（Model Context Protocol）用于把外部工具以统一协议提供给 Agent。

本项目的最小 MCP 配置文件格式示例见根目录 `mcp_config.json.example`：

{
  "servers": [
    {
      "name": "example",
      "command": ["python", "-m", "some_mcp_server"],
      "env": {}
    }
  ]
}

- `command`：以 stdio 方式启动 MCP server 的命令数组
- `env`：启动时附加环境变量
"""


@dataclass(frozen=True)
class MCPServerConfig:
    """一个 MCP Server 的启动配置。"""

    name: str
    command: list[str]
    env: dict[str, str]


def load_mcp_config(path: str) -> list[MCPServerConfig]:
    """从 JSON 文件读取 MCP server 配置列表。"""
    p = Path(path)
    data = json.loads(p.read_text(encoding="utf-8"))
    servers = []
    for s in data.get("servers") or []:
        servers.append(
            MCPServerConfig(
                name=str(s.get("name")),
                command=list(s.get("command") or []),
                env=dict(s.get("env") or {}),
            )
        )
    return servers
