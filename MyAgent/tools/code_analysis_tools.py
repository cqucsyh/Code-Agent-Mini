from __future__ import annotations

"""代码分析工具（Code Analysis Tools）

这一组工具提供“读懂代码结构”的基础能力，典型用于：
- 在修改代码前先了解文件里有哪些函数/类
- 分析 import 依赖，判断会影响哪些模块
- 做一些简单的度量（行数/函数数/类数）

实现说明：
- 使用 Python 内置 `ast`，因此只对 Python 文件有效
- 输出以字符串化 dict 为主，便于模型直接阅读
"""

import ast
import importlib.util
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .base import BaseTool, ToolResult


class ParseAstTool(BaseTool):
    name = "parse_ast"
    description = "Parse Python file AST and return structure. args: {path: str}"

    def run(self, args: dict[str, Any]) -> ToolResult:
        """解析指定 Python 文件的 AST，并返回顶层结构摘要。

        返回字段包括：functions/classes/imports（仅做最小展示）。
        """

        path = Path(args.get("path") or "")
        if not path.exists() or not path.is_file():
            return ToolResult(ok=False, output=f"Not a file: {path}")

        try:
            tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
        except SyntaxError as e:
            return ToolResult(ok=False, output=f"SyntaxError: {e}")

        funcs = []
        classes = []
        imports = []

        for node in tree.body:
            if isinstance(node, ast.FunctionDef):
                funcs.append(node.name)
            elif isinstance(node, ast.AsyncFunctionDef):
                funcs.append(node.name)
            elif isinstance(node, ast.ClassDef):
                classes.append(node.name)
            elif isinstance(node, ast.Import):
                for n in node.names:
                    imports.append(n.name)
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                for n in node.names:
                    imports.append(f"{mod}.{n.name}" if mod else n.name)

        out = {
            "functions": funcs,
            "classes": classes,
            "imports": imports,
        }
        return ToolResult(ok=True, output=str(out))


class GetFunctionSignatureTool(BaseTool):
    name = "get_function_signature"
    description = "Get a function signature from a Python file. args: {path: str, function: str}"

    def run(self, args: dict[str, Any]) -> ToolResult:
        """获取指定函数的签名信息。

        输入：
        - path: Python 文件路径
        - function: 函数名

        输出：
        - 成功：参数列表的字符串表示（来自 AST unparse）
        - 失败：错误信息
        """

        path = Path(args.get("path") or "")
        fn = str(args.get("function") or "")
        if not path.exists() or not path.is_file():
            return ToolResult(ok=False, output=f"Not a file: {path}")
        if not fn:
            return ToolResult(ok=False, output="Missing function")

        tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name == fn:
                return ToolResult(ok=True, output=ast.unparse(node.args))
        return ToolResult(ok=False, output=f"Function not found: {fn}")


class FindDependenciesTool(BaseTool):
    name = "find_dependencies"
    description = "Analyze python import dependencies. args: {path: str}"

    def run(self, args: dict[str, Any]) -> ToolResult:
        """分析文件的 import 依赖，并做粗粒度分类。

        输入：
        - path: Python 文件路径

        输出（字符串化 dict）：
        - stdlib: 标准库模块名列表
        - third_party: 第三方依赖列表
        - local: 未能解析到 spec 的模块（可能是本地模块或动态依赖）
        """

        path = Path(args.get("path") or "")
        if not path.exists() or not path.is_file():
            return ToolResult(ok=False, output=f"Not a file: {path}")

        tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
        imports: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for n in node.names:
                    imports.add(n.name.split(".")[0])
            elif isinstance(node, ast.ImportFrom):
                if node.module:
                    imports.add(node.module.split(".")[0])

        stdlib = []
        third_party = []
        local = []

        for mod in sorted(imports):
            spec = importlib.util.find_spec(mod)
            if spec is None or spec.origin is None:
                local.append(mod)
                continue
            origin = spec.origin
            if "site-packages" in origin or "dist-packages" in origin:
                third_party.append(mod)
            else:
                stdlib.append(mod)

        out = {"stdlib": stdlib, "third_party": third_party, "local": local}
        return ToolResult(ok=True, output=str(out))


class GetCodeMetricsTool(BaseTool):
    name = "get_code_metrics"
    description = "Compute basic code metrics. args: {path: str}"

    def run(self, args: dict[str, Any]) -> ToolResult:
        """统计一个 Python 文件的基础度量指标。

        当前指标：
        - lines: 总行数（按文本行统计）
        - functions: 函数数量（含 async）
        - classes: 类数量
        """

        path = Path(args.get("path") or "")
        if not path.exists() or not path.is_file():
            return ToolResult(ok=False, output=f"Not a file: {path}")

        text = path.read_text(encoding="utf-8", errors="replace")
        lines = text.splitlines()
        tree = ast.parse(text)

        funcs = sum(isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) for n in ast.walk(tree))
        classes = sum(isinstance(n, ast.ClassDef) for n in ast.walk(tree))

        out = {
            "lines": len(lines),
            "functions": funcs,
            "classes": classes,
        }
        return ToolResult(ok=True, output=str(out))
