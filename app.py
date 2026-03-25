import uuid

import json
import os
import time

import httpx
from flask import Flask, Response, jsonify, request
from flask_cors import CORS

from MyAgent.clients.llm_factory import build_llm_client
from MyAgent.core.agent import ReactCodeAgent
from MyAgent.core.config import load_config
from MyAgent.core.session import ChatSession
from MyAgent.tools.registry import build_default_tool_registry


"""Flask Web 网关

本文件提供一个最小 Web 后端，用于把 Agent 能力通过 HTTP 暴露出来。

接口：
- `GET /api/health`：健康检查
- `POST /api/chat`：同步请求（一次性返回 final/plan/steps）
- `POST /api/chat/stream`：SSE 流式请求（逐事件推送 plan/tool_call/tool_result/final）

会话：
- 通过 `session_id` 复用 `ChatSession`，实现多轮对话。
"""


app = Flask(__name__)
CORS(app)

cfg = load_config(None)
llm = build_llm_client(cfg)
tools = build_default_tool_registry()
agent = ReactCodeAgent(
    llm=llm,
    tools=tools,
    max_steps=cfg.max_steps,
    temperature=cfg.temperature,
    planner_enabled=cfg.planner_enabled,
    context_compress_every=cfg.context_compress_every,
    context_keep_last=cfg.context_keep_last,
)

_sessions: dict[str, ChatSession] = {}


def _rate_limit_allow(key: str, cost: float = 1.0) -> tuple[bool, dict]:
    rate_limiter_url = os.getenv("RATE_LIMITER_URL", "http://127.0.0.1:8081")
    timeout_s = float(os.getenv("RATE_LIMITER_TIMEOUT_S", "0.2"))

    try:
        resp = httpx.post(
            f"{rate_limiter_url}/v1/allow",
            json={"key": key, "cost": cost},
            timeout=timeout_s,
        )
    except Exception as e:
        return True, {"rate_limiter_error": str(e)}

    if resp.status_code == 200:
        return True, resp.json()
    if resp.status_code == 429:
        return False, resp.json()

    return True, {"rate_limiter_unexpected_status": resp.status_code, "body": resp.text}


@app.get("/api/health")
def health():
    return jsonify({"ok": True})


@app.post("/api/chat")
def chat():
    payload = request.get_json(force=True, silent=False) or {}
    message = (payload.get("message") or "").strip()
    session_id = payload.get("session_id")

    if not message:
        return jsonify({"error": "missing message"}), 400

    if not session_id:
        session_id = str(uuid.uuid4())

    allowed, detail = _rate_limit_allow(key=session_id, cost=1.0)
    if not allowed:
        return jsonify({"error": "rate_limited", "detail": detail, "session_id": session_id}), 429

    session = _sessions.get(session_id)
    if session is None:
        session = ChatSession()
        _sessions[session_id] = session

    result = agent.run(task=message, session=session)

    return jsonify(
        {
            "session_id": session_id,
            "final": result.final_text,
            "plan": result.plan,
            "steps": result.steps,
        }
    )


def _sse(event: str, data: dict) -> str:
    payload = json.dumps(data, ensure_ascii=False)
    return f"event: {event}\ndata: {payload}\n\n"


@app.post("/api/chat/stream")
def chat_stream():
    """SSE 流式对话接口。

客户端需要使用 `Accept: text/event-stream` 或类似方式读取事件流。
每条事件形如：
- event: <type>
- data: <json>

其中 type 对应 `ReactCodeAgent.run_stream()` 产出的事件类型。
    """

    payload = request.get_json(force=True, silent=False) or {}
    message = (payload.get("message") or "").strip()
    session_id = payload.get("session_id")

    if not message:
        return jsonify({"error": "missing message"}), 400

    if not session_id:
        session_id = str(uuid.uuid4())

    allowed, detail = _rate_limit_allow(key=session_id, cost=1.0)
    if not allowed:
        return jsonify({"error": "rate_limited", "detail": detail, "session_id": session_id}), 429

    session = _sessions.get(session_id)
    if session is None:
        session = ChatSession()
        _sessions[session_id] = session

    def generate():
        yield _sse("meta", {"session_id": session_id})
        for ev in agent.run_stream(task=message, session=session):
            et = ev.get("type") or "message"
            yield _sse(et, ev)
        yield _sse("done", {"ok": True})

    return Response(generate(), mimetype="text/event-stream")


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)
