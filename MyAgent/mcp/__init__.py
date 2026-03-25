"""MCP 集成模块

对外暴露两个入口：
- `load_mcp_config(path)`：读取 MCP 配置
- `MCPManager`：启动 MCP server 并将远端工具包装为本地工具

`ToolRegistry` 会在检测到环境变量 `MCP_CONFIG` 时自动使用它们加载工具。
"""

from .config import load_mcp_config
from .manager import MCPManager

__all__ = ["load_mcp_config", "MCPManager"]
