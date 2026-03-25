from __future__ import annotations

"""OpenAI-Compatible 客户端

很多模型服务（例如部分云厂商/自建网关）会提供与 OpenAI `chat/completions` 兼容的接口。
这个 client 只实现最小子集：
- POST `{base_url}/chat/completions`
- request body 包含：model / temperature / messages
- response 解析：`choices[0].message.content`

如果你要接入不兼容的服务，只需要新增一个 client（并在 factory 中选择），不必改 Agent。
"""

import os

import httpx

from .base_client import BaseLLMClient, LLMResponse


class OpenAICompatibleClient(BaseLLMClient):
    def __init__(self, *, api_key: str, base_url: str, model: str, timeout_s: float = 60.0):
        """创建 client。

        参数：
        - **api_key**：鉴权 key（从环境变量读取，不要硬编码进代码仓库）
        - **base_url**：OpenAI-compatible 网关地址（例如 https://api.openai.com/v1）
        - **model**：模型名（例如 gpt-4o-mini / deepseek-chat）
        - **timeout_s**：请求超时时间
        """

        self._api_key = api_key
        self._base_url = base_url.rstrip("/")
        self._model = model
        self._timeout_s = timeout_s

    def chat(self, *, system: str, messages: list[dict], temperature: float) -> LLMResponse:
        """调用 OpenAI-compatible Chat Completions 并返回文本。

        注意：
        - 这里没有实现 streaming；Web 的 SSE 是在 Agent 层做“步骤流”，而不是 token 流。
        - 如果要 token 级 streaming，需要改为 `stream=true` 并按 SSE/Chunked 格式解析。
        """

        url = f"{self._base_url}/chat/completions"
        headers = {"Authorization": f"Bearer {self._api_key}", "Content-Type": "application/json"}
        payload = {
            "model": self._model,
            "temperature": temperature,
            "messages": [{"role": "system", "content": system}] + messages,
        }

        with httpx.Client(timeout=self._timeout_s) as client:
            r = client.post(url, headers=headers, json=payload)
            r.raise_for_status()
            data = r.json()

        text = data["choices"][0]["message"]["content"]
        return LLMResponse(text=text)
