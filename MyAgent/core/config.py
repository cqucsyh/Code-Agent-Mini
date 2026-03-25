import json
import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv


@dataclass(frozen=True)
class AgentConfig:
    provider: str
    model: str
    base_url: str
    temperature: float
    max_steps: int
    planner_enabled: bool
    context_compress_every: int
    context_keep_last: int


def load_config(path: str | None) -> AgentConfig:
    load_dotenv(override=False)

    cfg = {}
    if path:
        p = Path(path)
        cfg = json.loads(p.read_text(encoding="utf-8"))

    provider = str(cfg.get("provider") or "openai_compatible")
    model = str(cfg.get("model") or os.getenv("OPENAI_MODEL") or "gpt-4o-mini")
    base_url = str(cfg.get("base_url") or os.getenv("OPENAI_BASE_URL") or "https://api.openai.com/v1")

    temperature = float(cfg.get("temperature") if "temperature" in cfg else (os.getenv("DM_TEMPERATURE") or 0.2))
    max_steps = int(cfg.get("max_steps") if "max_steps" in cfg else (os.getenv("DM_MAX_STEPS") or 30))

    planner_enabled = bool(cfg.get("planner_enabled") if "planner_enabled" in cfg else True)
    context_compress_every = int(cfg.get("context_compress_every") if "context_compress_every" in cfg else 5)
    context_keep_last = int(cfg.get("context_keep_last") if "context_keep_last" in cfg else 3)

    return AgentConfig(
        provider=provider,
        model=model,
        base_url=base_url,
        temperature=temperature,
        max_steps=max_steps,
        planner_enabled=planner_enabled,
        context_compress_every=context_compress_every,
        context_keep_last=context_keep_last,
    )
