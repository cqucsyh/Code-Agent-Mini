from __future__ import annotations

"""执行类工具（Execution Tools）

这些工具允许 Agent 在本机执行代码/命令，从而完成：
- 快速验证某段 Python 逻辑
- 运行脚本、查看输出
- 执行 shell 命令（非常强大，也需要注意安全边界）

重要提示：
- `run_shell` 是高风险能力，实际产品化时建议加白名单/沙箱/权限隔离。
"""

import json
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from .base import BaseTool, ToolResult


class RunPythonTool(BaseTool):
    name = "run_python"
    description = "Run python code. args: {code: str}"

    def run(self, args: dict[str, Any]) -> ToolResult:
        """执行一段 Python 代码，并返回 stdout/stderr 与 exit_code。"""
        code = str(args.get("code") or "")
        if not code:
            return ToolResult(ok=False, output="Missing code")

        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "snippet.py"
            p.write_text(code, encoding="utf-8")
            proc = subprocess.run([sys.executable, str(p)], capture_output=True, text=True)

        out = "".join(
            [
                f"exit_code: {proc.returncode}\n",
                "stdout:\n",
                proc.stdout,
                "\nstderr:\n",
                proc.stderr,
            ]
        )
        return ToolResult(ok=proc.returncode == 0, output=out)


class RunShellTool(BaseTool):
    name = "run_shell"
    description = "Run a shell command. args: {command: str}"

    def run(self, args: dict[str, Any]) -> ToolResult:
        """执行一条 shell 命令，并返回 stdout/stderr 与 exit_code。"""
        command = str(args.get("command") or "")
        if not command:
            return ToolResult(ok=False, output="Missing command")

        proc = subprocess.run(command, shell=True, capture_output=True, text=True)
        out = "".join(
            [
                f"exit_code: {proc.returncode}\n",
                "stdout:\n",
                proc.stdout,
                "\nstderr:\n",
                proc.stderr,
            ]
        )
        return ToolResult(ok=proc.returncode == 0, output=out)


class TaskCompleteTool(BaseTool):
    name = "task_complete"
    description = "Mark task complete. args: {summary: str}"

    def run(self, args: dict[str, Any]) -> ToolResult:
        """显式告知 Agent“任务已完成”。

在 ReAct 循环中，如果模型选择调用该工具，Agent 会立刻结束并把 summary 作为最终输出。
        """

        summary = str(args.get("summary") or "")
        return ToolResult(ok=True, output=summary or "Task marked complete")
