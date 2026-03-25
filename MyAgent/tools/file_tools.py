from __future__ import annotations

"""文件相关工具（File Tools）

这一组工具覆盖了 Code Agent 最常见的能力：
- 列目录、读文件、写文件
- 通过正则搜索定位信息
- **按行编辑（edit_file）**：这是让 Agent 具备“精确修改代码”的关键能力

说明：
- 所有路径都以当前进程工作目录为基准（CLI/Web 启动目录）
- 读文件会带行号，便于模型做后续编辑决策
"""

import os
import re
from pathlib import Path
from typing import Any

from .base import BaseTool, ToolResult


class ListDirectoryTool(BaseTool):
    name = "list_directory"
    description = "List directory contents. args: {path: str, recursive?: bool, type?: 'file'|'dir'|'any'}"

    def run(self, args: dict[str, Any]) -> ToolResult:
        """列出目录内容。

        args:
        - path: 目录路径
        - recursive: 是否递归
        - type: file/dir/any
        """

        path = Path(args.get("path") or ".")
        recursive = bool(args.get("recursive") or False)
        type_filter = str(args.get("type") or "any")

        if not path.exists() or not path.is_dir():
            return ToolResult(ok=False, output=f"Not a directory: {path}")

        items: list[Path] = []
        if recursive:
            items = [p for p in path.rglob("*")]
        else:
            items = [p for p in path.iterdir()]

        out_lines: list[str] = []
        for p in sorted(items, key=lambda x: str(x)):
            if type_filter == "file" and not p.is_file():
                continue
            if type_filter == "dir" and not p.is_dir():
                continue
            kind = "dir" if p.is_dir() else "file"
            rel = str(p)
            out_lines.append(f"{kind}\t{rel}")

        return ToolResult(ok=True, output="\n".join(out_lines) or "(empty)")


class ReadFileTool(BaseTool):
    name = "read_file"
    description = "Read a text file. args: {path: str, start_line?: int, end_line?: int}"

    def run(self, args: dict[str, Any]) -> ToolResult:
        """读取文本文件并按行号返回。

        args:
        - path: 文件路径
        - start_line/end_line: 可选行范围（1-index）
        """

        path = Path(args.get("path") or "")
        if not path.exists() or not path.is_file():
            return ToolResult(ok=False, output=f"Not a file: {path}")

        start_line = args.get("start_line")
        end_line = args.get("end_line")

        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()

        if start_line is None and end_line is None:
            start = 1
            end = len(lines)
        else:
            start = int(start_line or 1)
            end = int(end_line or len(lines))
            start = max(1, start)
            end = min(len(lines), end)

        sliced = lines[start - 1 : end]
        numbered = [f"{i + start:4d}: {line}" for i, line in enumerate(sliced)]
        return ToolResult(ok=True, output="\n".join(numbered))


class CreateFileTool(BaseTool):
    name = "create_file"
    description = "Create or overwrite a text file. args: {path: str, content: str}"

    def run(self, args: dict[str, Any]) -> ToolResult:
        """创建或覆盖一个文本文件。

        典型用途：
        - 生成新脚本/配置文件
        - 大段写入（如果只改少量行，优先用 `edit_file`）
        """

        path = Path(args.get("path") or "")
        content = str(args.get("content") or "")

        if not path:
            return ToolResult(ok=False, output="Missing path")

        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return ToolResult(ok=True, output=f"Wrote {len(content)} bytes to {path}")


class SearchInFileTool(BaseTool):
    name = "search_in_file"
    description = "Regex search in a file with context. args: {path: str, pattern: str, context?: int}"

    def run(self, args: dict[str, Any]) -> ToolResult:
        """在文件中进行正则搜索。

        返回会包含：
        - 命中行号
        - 命中行上下文（默认前后 2 行）

        典型用途：
        - 定位函数/类/关键字符串
        - 编辑前先找落点
        """

        path = Path(args.get("path") or "")
        pattern = str(args.get("pattern") or "")
        context = int(args.get("context") or 2)

        if not path.exists() or not path.is_file():
            return ToolResult(ok=False, output=f"Not a file: {path}")
        if not pattern:
            return ToolResult(ok=False, output="Missing pattern")

        try:
            regex = re.compile(pattern)
        except re.error as e:
            return ToolResult(ok=False, output=f"Invalid regex: {e}")

        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        hits: list[str] = []

        for i, line in enumerate(lines):
            if regex.search(line):
                start = max(0, i - context)
                end = min(len(lines), i + context + 1)
                hits.append(f"--- match at line {i+1} ---")
                for j in range(start, end):
                    hits.append(f"{j+1:4d}: {lines[j]}")

        return ToolResult(ok=True, output="\n".join(hits) or "(no matches)")


class EditFileTool(BaseTool):
    name = "edit_file"
    description = (
        "Edit a file by 1-indexed line range. args: "
        "{path: str, operation: 'insert'|'replace'|'delete', start_line: int, end_line?: int, content?: str}"
    )

    def run(self, args: dict[str, Any]) -> ToolResult:
        """按行编辑文件（insert/replace/delete）。

        这是 Code Agent 最核心的“写代码”工具。

        args:
        - path: 文件路径
        - operation: insert/replace/delete
        - start_line: 起始行（1-index）
        - end_line: 结束行（replace/delete 使用，可省略，默认等于 start_line）
        - content: 新内容（insert/replace 使用）

        约定：
        - insert: 在 start_line 之前插入
        - replace/delete: 作用于 [start_line, end_line]
        """

        path = Path(args.get("path") or "")
        operation = str(args.get("operation") or "").strip().lower()
        start_line = args.get("start_line")
        end_line = args.get("end_line")
        content = str(args.get("content") or "")

        if not path:
            return ToolResult(ok=False, output="Missing path")
        if operation not in {"insert", "replace", "delete"}:
            return ToolResult(ok=False, output=f"Invalid operation: {operation}")
        if start_line is None:
            return ToolResult(ok=False, output="Missing start_line")

        start = int(start_line)
        if start < 1:
            return ToolResult(ok=False, output="start_line must be >= 1")

        if operation == "insert":
            end = start - 1
        else:
            end = int(end_line or start)
            if end < start:
                return ToolResult(ok=False, output="end_line must be >= start_line")

        if path.exists() and path.is_file():
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        else:
            lines = []

        insert_at = min(start - 1, len(lines))
        replace_from = min(start - 1, len(lines))
        replace_to = min(end, len(lines))

        new_lines = content.splitlines() if content else []

        if operation == "insert":
            updated = lines[:insert_at] + new_lines + lines[insert_at:]
        elif operation == "replace":
            updated = lines[:replace_from] + new_lines + lines[replace_to:]
        else:  # delete
            updated = lines[:replace_from] + lines[replace_to:]

        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(updated) + ("\n" if updated else ""), encoding="utf-8")

        return ToolResult(
            ok=True,
            output=(
                f"Edited {path} operation={operation} start_line={start} end_line={end}. "
                f"New line count: {len(updated)}"
            ),
        )
