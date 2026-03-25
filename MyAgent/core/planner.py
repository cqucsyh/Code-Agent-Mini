from __future__ import annotations

"""任务规划器（Planner）

Planner 的目标：在真正进入 ReAct 工具循环之前，先让模型给出一个“短计划”。

为什么要做计划：
- 降低无效工具调用：模型先明确要做哪些步骤，再逐步执行。
- 方便前端展示：Web/SSE 可以先展示 plan，让用户知道 Agent 打算怎么做。

本项目的 Planner 约束：
- **只输出 JSON**
- JSON 必须是一个长度 3-8 的字符串数组

如果规划失败（解析失败/不符合格式），会返回 None，Agent 会退化为无计划模式继续执行。
"""

import json

from MyAgent.clients.base_client import BaseLLMClient

from .prompts import PLANNER_PROMPT


def build_plan(llm: BaseLLMClient, *, task: str, temperature: float) -> list[str] | None:
    """为任务生成一个结构化计划。

    参数：
    - **llm**：底层模型客户端
    - **task**：用户任务
    - **temperature**：采样温度

    返回：
    - 成功：`list[str]`（3-8 步）
    - 失败：None
    """

    try:
        r = llm.chat(system=PLANNER_PROMPT, messages=[{"role": "user", "content": task}], temperature=temperature)
        data = json.loads(r.text)
        if isinstance(data, list) and all(isinstance(x, str) for x in data) and 3 <= len(data) <= 8:
            return data
        return None
    except Exception:
        return None
