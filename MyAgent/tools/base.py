from __future__ import annotations

"""工具接口定义（Tool Base）

在 ReAct Agent 中，工具（Tool）是 Agent 能够“行动”的唯一方式。

模型本身只输出“要调用哪个工具 + 参数（JSON）”。
真正的 IO/执行（读写文件、跑命令、解析 AST）都由 Tool 来完成。

本项目把所有工具统一为一个最小接口：
- `BaseTool.run(args) -> ToolResult`

其中 args 必须是 dict（对应模型输出 JSON 的 args 字段）。
"""

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class ToolResult:
    """工具执行结果。

字段：
- **ok**：是否执行成功（成功/失败由工具自行定义）
- **output**：给模型看的文本输出（非常重要：模型会基于它决定下一步动作）
    """

    ok: bool
    output: str


class BaseTool:
    """工具基类。

每个工具必须提供：
- `name`: 工具名（模型会在 JSON 中引用）
- `description`: 工具描述（会注入到 system prompt 供模型参考）
- `run(args)`: 执行入口

建议：
- 工具输出尽量“结构化 + 可读”（例如带行号的文件内容、明确的错误信息）
- 避免输出过长（否则会撑爆上下文），必要时加分页/截断
    """

    name: str
    description: str

    def run(self, args: dict[str, Any]) -> ToolResult:
        raise NotImplementedError
