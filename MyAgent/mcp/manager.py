from __future__ import annotations

"""MCP 管理器（最小实现）

职责：
- 按配置启动 MCP server（stdio）
- 读取 tools/list
- 将 MCP 工具包装为本地 `BaseTool`，从而可被 `ToolRegistry` 直接注册

包装后的工具命名规则：
- 原 MCP 工具名为 `navigate`
- 本地工具名为 `mcp_navigate`

这样 Agent 不需要“懂 MCP 协议细节”，只需要像调用普通工具一样调用即可。
"""

import os
from dataclasses import dataclass
from typing import Any

from MyAgent.tools.base import BaseTool, ToolResult

from .client import MCPProcessClient
from .config import MCPServerConfig


class MCPWrappedTool(BaseTool):
    def __init__(self, *, client: MCPProcessClient, tool_name: str, description: str):
        """把一个 MCP tool 包装成本地 Tool。"""
        self._client = client
        self.name = f"mcp_{tool_name}"
        self.description = description or "MCP tool"
        self._tool_name = tool_name

    def run(self, args: dict[str, Any]) -> ToolResult:
        """调用 MCP 的 tools/call 并返回字符串化结果。"""
        try:
            result = self._client.call_tool(self._tool_name, args)
            return ToolResult(ok=True, output=str(result))
        except Exception as e:
            return ToolResult(ok=False, output=f"MCP tool call failed: {e}")


@dataclass
class MCPServerHandle:
    """一个已启动 MCP server 的句柄（包含 client 与包装后的 tools）。"""

    name: str
    client: MCPProcessClient
    tools: list[MCPWrappedTool]


class MCPManager:
    def __init__(self):
        """管理多个 MCP server 的生命周期。"""
        self._handles: list[MCPServerHandle] = []

    def start(self, server: MCPServerConfig) -> MCPServerHandle:
        """启动一个 MCP server，并把它的工具列表包装返回。"""
        env = os.environ.copy()
        env.update(server.env)
        client = MCPProcessClient(command=server.command, env=env)
        tool_defs = client.list_tools()
        tools = [MCPWrappedTool(client=client, tool_name=t.name, description=t.description) for t in tool_defs]
        handle = MCPServerHandle(name=server.name, client=client, tools=tools)
        self._handles.append(handle)
        return handle

    def stop_all(self) -> None:
        """停止所有 MCP server 进程。"""
        for h in self._handles:
            h.client.close()
        self._handles.clear()
