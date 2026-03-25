from __future__ import annotations

"""LLM 客户端抽象层（Client Abstraction）

这一层的目标：把“不同模型提供方的 API 差异”隔离在 Agent 核心之外。

Agent 只依赖一个最小接口：
- `chat(system, messages, temperature) -> LLMResponse`

其中 messages 采用 OpenAI 风格：`[{"role": "user", "content": "..."}, ...]`

这样做的好处：
- 你后续想接入 DeepSeek/OpenAI/Claude/Gemini 或本地模型网关时，只需要新增 client 实现
- `ReactCodeAgent` 不需要修改
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class LLMResponse:
    """一次 LLM 调用的标准化返回。

当前最小实现只保留 `text`：模型输出的完整文本。
如果你后续要支持 logprobs、usage token 统计、tool calling 等，可以在这里扩展字段。
    """

    text: str


class BaseLLMClient:
    """所有 LLM client 的基类。

约定：
- `system`：system prompt
- `messages`：对话消息数组（不包含 system）
- `temperature`：采样温度
    """

    def chat(self, *, system: str, messages: list[dict], temperature: float) -> LLMResponse:
        raise NotImplementedError
