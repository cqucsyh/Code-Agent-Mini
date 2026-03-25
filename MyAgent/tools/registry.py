from __future__ import annotations

"""工具注册表（Tool Registry）

本模块负责把“可调用工具”组织成一个可检索的字典结构，供 `ReactCodeAgent` 使用。

核心概念：
- **Tool**：一个具名能力（如读文件/跑命令/AST 分析），统一实现 `BaseTool.run(args)`。
- **ToolRegistry**：工具集合，提供 `get(name)` 和 `list_tools()`。

为什么需要 Registry：
- Agent 在解析模型输出的 `{"tool": "xxx"}` 后，需要快速把工具名映射到实现。
- system prompt 需要把工具列表注入（工具名 + 描述），模型才知道“有哪些工具能用”。

MCP 扩展：
- 如果设置环境变量 `MCP_CONFIG`，会读取配置并启动 MCP server 进程。
- MCP server 提供的 tools 会被包装为本地工具，工具名以 `mcp_` 前缀注册。

这是最小实现：
- MCP 启动失败会被吞掉（为了不影响无 MCP 场景的使用）。
  你后续可以把异常打印出来，或暴露到 Web 日志里做更好的可观测性。
"""

from dataclasses import dataclass
import os

from .base import BaseTool
from .file_tools import CreateFileTool, EditFileTool, ListDirectoryTool, ReadFileTool, SearchInFileTool
from .code_analysis_tools import FindDependenciesTool, GetCodeMetricsTool, GetFunctionSignatureTool, ParseAstTool
from .execution_tools import RunPythonTool, RunShellTool, TaskCompleteTool
from MyAgent.mcp import MCPManager, load_mcp_config


@dataclass
class ToolRegistry:
    """工具注册表。

    - `tools`: key 是工具名（字符串），value 是工具对象。
    """

    tools: dict[str, BaseTool]

    def get(self, name: str) -> BaseTool | None:
        """按工具名获取工具对象；不存在则返回 None。"""
        return self.tools.get(name)

    def list_tools(self) -> list[BaseTool]:
        """返回所有工具列表（用于 prompt 注入或 UI 展示）。"""
        return list(self.tools.values())


def build_default_tool_registry() -> ToolRegistry:
    """构建默认工具集合。

    你可以在这里扩展：
- 增加更多内置工具（如 run_tests/run_linter）
- 按配置开关工具
- 按运行环境限制危险工具（例如生产环境禁用 run_shell）
    """

    tool_list: list[BaseTool] = [  #工具列表
        ListDirectoryTool(),
        ReadFileTool(),
        CreateFileTool(),
        EditFileTool(),
        SearchInFileTool(),
        ParseAstTool(),
        GetFunctionSignatureTool(),
        FindDependenciesTool(),
        GetCodeMetricsTool(),
        RunPythonTool(),
        RunShellTool(),
        TaskCompleteTool(),
    ]

    mcp_config_path = os.getenv("MCP_CONFIG")  #检查是否启用MVP
    if mcp_config_path:
        try:
            servers = load_mcp_config(mcp_config_path)  #走MCP加载链路
            mgr = MCPManager()
            for s in servers:
                handle = mgr.start(s)
                tool_list.extend(handle.tools)
        except Exception:
            pass  #跳过MCP加载，只保留本地工具

    return ToolRegistry(tools={t.name: t for t in tool_list})
