"""提示词（Prompts）

本项目采用非常“硬约束”的 ReAct 输出协议，用来降低 Agent 解析难度：

模型每一轮输出只能是二选一：
1) **工具调用**：一行 JSON，例如：
   `{ "tool": "read_file", "args": {"path": "a.py"} }`
2) **最终回答**：以 `FINAL:` 开头，例如：
   `FINAL: ...`

这样做的好处：
- 解析简单：不需要复杂的 function calling / tool schema 适配。
- 行为稳定：模型要么调用工具、要么结束任务。

注意：为了让模型知道“有哪些工具可以调用、参数怎么写”，我们会把工具列表（tool help）
动态拼进 system prompt（见 `build_system_prompt`）。
"""

def build_system_prompt(*, tool_help: str) -> str:
    """构建 system prompt。

    参数：
    - **tool_help**：由 ToolRegistry 生成的工具说明字符串（包含工具名与描述）。

    这里返回的是 system prompt 文本，将在每次 `llm.chat()` 调用时作为 `system` 传入。
    """

    return f"""You are a code-focused AI agent using the ReAct loop.

You must output either:
1) A tool call as a single line JSON object with keys:
   {{"tool": "<tool_name>", "args": {{...}}}}
OR
2) A final answer prefixed by: FINAL:

Available tools:
{tool_help}

Rules:
- If you need to inspect or change files, use tools.
- When you call a tool, wait for the tool result and continue.
- Keep tool args minimal and valid JSON.
"""


PLANNER_PROMPT = """You are a task planner for a code agent.
Return a JSON list of 3-8 short steps to solve the task.
Only output JSON.
"""


COMPRESS_PROMPT = """Summarize the conversation into a compact memory useful for continuing the task.
Include:
- Current goal
- Important files/paths
- Tool results/errors
- Decisions made
Write in plain text.
"""
