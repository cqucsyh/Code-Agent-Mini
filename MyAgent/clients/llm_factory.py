import os

from MyAgent.core.config import AgentConfig

from .openai_compatible_client import OpenAICompatibleClient


def build_llm_client(cfg: AgentConfig):
    """根据配置创建 LLM client。

当前最小实现只支持 `openai_compatible`：
- 通过 `.env` 提供 `OPENAI_API_KEY` / `OPENAI_BASE_URL` / `OPENAI_MODEL`

你后续要扩展多模型支持时，常见做法：
- 新增 client（claude/gemini/deepseek 等）
- 在这里按 `cfg.provider` 分支选择
    """

    if cfg.provider not in {"openai_compatible", "openai"}:
        raise ValueError(f"Unsupported provider: {cfg.provider}")

    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        raise RuntimeError("Missing OPENAI_API_KEY in environment")

    return OpenAICompatibleClient(api_key=api_key, base_url=cfg.base_url, model=cfg.model)
