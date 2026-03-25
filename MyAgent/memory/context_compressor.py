from __future__ import annotations

"""上下文压缩器（Context Compressor）

LLM 的上下文窗口有限，长对话会不断累积 token。
本模块提供一个简单的“自动摘要”策略：

- 保留最近 `keep_last` 条消息原文
- 将更早的消息合并为一段 `session.summary`

`ReactCodeAgent` 在每轮构建提示词时，会把 `session.summary` 作为 system message 注入，
从而在减少 token 的同时，保留继续完成任务所需的关键信息。

这是一个最小实现：
- 没有做向量检索、长期记忆、文件索引等复杂能力
- 但足够展示“对话压缩”在工程上的基本形态
"""

from MyAgent.clients.base_client import BaseLLMClient

from MyAgent.core.prompts import COMPRESS_PROMPT
from MyAgent.core.session import ChatSession


def compress_session(llm: BaseLLMClient, *, session: ChatSession, temperature: float, keep_last: int) -> None:
    """压缩会话历史。

    触发条件由上层（`ReactCodeAgent`）控制，例如每 5 步压缩一次。

    参数：
    - **llm**：用于生成摘要的模型
    - **session**：要被压缩的会话对象（会被原地修改）
    - **temperature**：摘要生成的温度
    - **keep_last**：保留最近 N 条消息原文
    """

    if len(session.messages) <= keep_last:
        return

    recent = session.last_n(keep_last)
    older = session.messages[: -keep_last]

    messages = [
        {"role": "user", "content": "Summarize this conversation context."},
        {
            "role": "user",
            "content": "\n".join([f"{m.role}: {m.content}" for m in older]),
        },
    ]

    r = llm.chat(system=COMPRESS_PROMPT, messages=messages, temperature=temperature)
    session.summary = r.text.strip()
    session.messages = recent
