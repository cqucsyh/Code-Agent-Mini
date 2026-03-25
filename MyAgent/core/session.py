from __future__ import annotations

"""会话数据结构（Chat Session）

这个文件只做一件事：定义 Agent 在一次或多次对话中要保存的“状态”。

在本项目里，Agent 的“记忆”分两层：
- **messages**：完整对话消息列表（用户/助手/工具结果都会以 message 形式写入）
- **summary**：当对话过长时，会由 `context_compressor` 把较早的 messages 压缩成摘要，
  避免提示词超长。

这些结构尽量保持简单，便于你从零理解 ReAct Agent 如何把“工具执行结果”回灌给模型。
"""

from dataclasses import dataclass, field


@dataclass
class ChatMessage:
    """一条对话消息。

    - **role**：角色，通常是 `user` / `assistant`。
      在本项目中，工具结果也会被作为 `assistant` 内容写回（便于模型读取）。
    - **content**：消息文本。
    """

    role: str
    content: str


@dataclass
class ChatSession:
    """一次会话的可变状态。

    `ChatSession` 会被 CLI 或 Web 层复用，从而实现“多轮对话”。

    - **messages**：按时间顺序追加的消息列表。
    - **summary**：压缩后的历史摘要（可为空）。
    """

    messages: list[ChatMessage] = field(default_factory=list)
    summary: str = ""

    def add(self, role: str, content: str) -> None:
        """向会话追加一条消息。"""
        self.messages.append(ChatMessage(role=role, content=content))

    def last_n(self, n: int) -> list[ChatMessage]:
        """返回最近 n 条消息（不足 n 则返回全部）。"""
        return self.messages[-n:]
