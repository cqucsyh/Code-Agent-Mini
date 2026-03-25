from __future__ import annotations

"""ReAct Code Agent 核心实现

这个文件是整个项目最重要的部分：实现“推理-行动（ReAct）”循环。

核心思想：
- 模型负责：决定下一步要做什么（调用哪个工具/输入什么参数/什么时候结束）
- 工具负责：执行真实操作（读写文件、运行命令、分析代码等）
- Agent 负责：把工具结果写回上下文，驱动下一轮模型推理

本项目采用极简的工具调用协议（详见 `core/prompts.py`）：
- 模型输出 `FINAL: ...` 表示结束
- 否则必须输出一行 JSON：`{"tool": "...", "args": {...}}`

同时本文件提供两种运行形态：
- `run()`：同步一次性返回结果（适合 CLI）
- `run_stream()`：generator 按步骤产出事件（适合 Web/SSE 实时展示）
"""

import json
from dataclasses import dataclass
from typing import Any

from MyAgent.clients.base_client import BaseLLMClient
from MyAgent.memory.context_compressor import compress_session
from MyAgent.tools.base import ToolResult
from MyAgent.tools.registry import ToolRegistry

from .planner import build_plan
from .prompts import build_system_prompt
from .session import ChatSession


@dataclass
class AgentStep:
    """（预留）表示一步执行。

当前版本主要用 dict 事件（见 `run_stream`），这个 dataclass 先保留作为可能的强类型替代。
"""

    kind: str  # 'tool' | 'final' | 'error'
    content: str


@dataclass
class RunResult:
    """一次 `run()` 的汇总结果。

字段：
- `final_text`: 最终输出文本（可能是错误信息或正常回答）
- `plan`: Planner 产出的计划（或 None）
- `steps`: 过程事件（来自 `run_stream` 的事件列表）
"""

    final_text: str | None
    plan: list[str] | None
    steps: list[dict]


class ReactCodeAgent:
    """最小可用的 ReAct Code Agent。

你可以把它看成一个“状态机驱动器”：
- 输入：用户任务 + session
- 输出：最终回答（同步）或事件流（流式）
"""

    def __init__(
        self,
        *,
        llm: BaseLLMClient,
        tools: ToolRegistry,
        max_steps: int,
        temperature: float,
        planner_enabled: bool,
        context_compress_every: int,
        context_keep_last: int,
    ):
        self._llm = llm
        self._tools = tools
        self._max_steps = max_steps
        self._temperature = temperature
        self._planner_enabled = planner_enabled
        self._context_compress_every = context_compress_every
        self._context_keep_last = context_keep_last

    def run(self, *, task: str, session: ChatSession) -> RunResult:
        """同步执行一次任务并返回汇总结果。

内部实现直接消费 `run_stream()`，所以同步/流式两种模式的行为是一致的。
        """

        steps: list[dict] = []
        final_text: str | None = None
        plan: list[str] | None = None
        for event in self.run_stream(task=task, session=session):
            steps.append(event)
            if event.get("type") == "plan":
                plan = event.get("plan")
            if event.get("type") == "final":
                final_text = event.get("content")
        return RunResult(final_text=final_text, plan=plan, steps=steps)

    def run_stream(self, *, task: str, session: ChatSession):
        """流式执行（generator）。

会逐步 yield 事件 dict，典型事件类型：
- `plan`: 规划结果
- `memory`: 会话压缩后的摘要
- `model`: 模型原始输出（用于调试/展示）
- `tool_call`: 即将调用某个工具
- `tool_result`: 工具执行结果
- `final`: 最终输出

Web 层的 SSE 会把这些事件逐条推送给前端。
        """

        if self._planner_enabled:
            plan = build_plan(self._llm, task=task, temperature=self._temperature)
        else:
            plan = None

        yield {"type": "plan", "plan": plan}

        # 把用户输入写入会话（作为后续提示词的一部分）
        session.add("user", task)

        tool_help = "\n".join([f"- {t.name}: {t.description}" for t in self._tools.list_tools()])
        system_prompt = build_system_prompt(tool_help=tool_help)

        for step_idx in range(self._max_steps):
            if self._context_compress_every > 0 and step_idx > 0 and step_idx % self._context_compress_every == 0:
                compress_session(
                    self._llm,
                    session=session,
                    temperature=self._temperature,
                    keep_last=self._context_keep_last,
                )
                if session.summary:
                    yield {"type": "memory", "summary": session.summary}

            prompt_msgs = []
            if session.summary:
                prompt_msgs.append({"role": "system", "content": f"Memory summary:\n{session.summary}"})

            if plan:
                prompt_msgs.append({"role": "system", "content": "Plan:\n" + "\n".join([f"- {p}" for p in plan])})

            prompt_msgs.extend([{"role": m.role, "content": m.content} for m in session.messages])

            r = self._llm.chat(system=system_prompt, messages=prompt_msgs, temperature=self._temperature)
            text = r.text.strip()
            yield {"type": "model", "content": text}

            if text.startswith("FINAL:"):
                final = text[len("FINAL:") :].strip()
                session.add("assistant", final)
                yield {"type": "final", "content": final}
                return

            # 解析工具调用 JSON。
            # 这里刻意保持“严格”：模型输出无法解析为 JSON 时直接停止并返回 error。
            try:
                tool_call = json.loads(text)
            except Exception:
                err = f"Model output is neither FINAL nor JSON tool call. Output: {text[:500]}"
                session.add("assistant", err)
                yield {"type": "error", "content": err}
                return

            tool_name = str(tool_call.get("tool") or "")
            tool_args = tool_call.get("args")
            if not isinstance(tool_args, dict):
                tool_args = {}

            tool = self._tools.get(tool_name)
            if tool is None:
                out = f"Unknown tool: {tool_name}"
                session.add("assistant", out)
                yield {"type": "tool_error", "tool": tool_name, "output": out}
                return

            yield {"type": "tool_call", "tool": tool_name, "args": tool_args}
            result: ToolResult = tool.run(tool_args)
            tool_msg = f"TOOL_RESULT {tool_name} ok={result.ok}\n{result.output}"
            session.add("assistant", tool_msg)
            yield {"type": "tool_result", "tool": tool_name, "ok": result.ok, "output": result.output}

            if tool_name == "task_complete":
                final = result.output
                yield {"type": "final", "content": final}
                return

        yield {"type": "final", "content": "Max steps exceeded"}
