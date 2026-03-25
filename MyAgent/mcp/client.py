from __future__ import annotations

"""MCP 进程客户端（最小实现）

本模块实现一个最小 MCP client：
- 通过 `subprocess.Popen` 以 **stdio** 方式启动 MCP server
- 通过 JSON-RPC 2.0 发送请求、逐行读取响应

本项目只用到 MCP 的两个能力：
- `tools/list`：列出服务器提供的工具列表
- `tools/call`：调用指定工具

注意：这是教学/最小实现，做了很多简化：
- 假设 server 的响应是“按行 JSON”返回（每行一个完整 JSON）
- 没有实现并发请求的多路复用（用 lock 串行化请求）
- stderr 未消费（复杂场景可能需要异步读取避免缓冲区阻塞）
"""

import json
import subprocess
import threading
from dataclasses import dataclass
from typing import Any


@dataclass
class MCPToolDef:
    """MCP 工具定义（从 tools/list 返回中抽取）。"""

    name: str
    description: str
    input_schema: dict[str, Any]


class MCPProcessClient:
    def __init__(self, *, command: list[str], env: dict[str, str] | None = None):
        """启动 MCP server 进程并建立 stdio 通道。"""
        self._proc = subprocess.Popen(
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=env,
            bufsize=1,
        )
        if self._proc.stdin is None or self._proc.stdout is None:
            raise RuntimeError("Failed to open stdio for MCP process")

        self._lock = threading.Lock()
        self._next_id = 1

    def _rpc(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        """发送一次 JSON-RPC 请求并等待对应 id 的响应。"""
        with self._lock:
            rid = self._next_id
            self._next_id += 1
            req = {"jsonrpc": "2.0", "id": rid, "method": method, "params": params or {}}
            self._proc.stdin.write(json.dumps(req) + "\n")
            self._proc.stdin.flush()

            while True:
                line = self._proc.stdout.readline()
                if not line:
                    raise RuntimeError("MCP process terminated")
                resp = json.loads(line)
                if resp.get("id") == rid:
                    return resp

    def list_tools(self) -> list[MCPToolDef]:
        """调用 `tools/list` 并返回工具定义列表。"""
        resp = self._rpc("tools/list")
        if "error" in resp:
            raise RuntimeError(str(resp["error"]))
        tools = []
        for t in resp.get("result", {}).get("tools") or []:
            tools.append(
                MCPToolDef(
                    name=str(t.get("name")),
                    description=str(t.get("description")) if t.get("description") else "",
                    input_schema=dict(t.get("inputSchema") or {}),
                )
            )
        return tools

    def call_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        """调用 `tools/call`，返回 MCP server 给出的 result。"""
        resp = self._rpc("tools/call", {"name": name, "arguments": arguments})
        if "error" in resp:
            raise RuntimeError(str(resp["error"]))
        return resp.get("result")

    def close(self) -> None:
        try:
            self._proc.terminate()
        except Exception:
            pass
