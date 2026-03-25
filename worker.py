import json
import os
import uuid
from typing import Any, Dict, Iterator

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse

from MyAgent.clients.llm_factory import build_llm_client
from MyAgent.core.agent import ReactCodeAgent
from MyAgent.core.config import load_config
from MyAgent.core.session import ChatSession
from MyAgent.tools.registry import build_default_tool_registry


app = FastAPI(title="DM-Agent Worker")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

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


@app.get("/v1/health")
def health() -> Dict[str, Any]:
    return {"ok": True}


def _get_session(session_id: str | None) -> tuple[str, ChatSession]:
    if not session_id:
        session_id = str(uuid.uuid4())

    session = _sessions.get(session_id)
    if session is None:
        session = ChatSession()
        _sessions[session_id] = session

    return session_id, session


@app.post("/v1/chat")
def chat(payload: Dict[str, Any]) -> Dict[str, Any]:
    message = (payload.get("message") or "").strip()
    session_id = payload.get("session_id")

    if not message:
        raise HTTPException(status_code=400, detail="missing message")

    session_id, session = _get_session(session_id)
    result = agent.run(task=message, session=session)

    return {
        "session_id": session_id,
        "final": result.final_text,
        "plan": result.plan,
        "steps": result.steps,
    }


def _sse(event: str, data: Dict[str, Any]) -> str:
    payload = json.dumps(data, ensure_ascii=False)
    return f"event: {event}\ndata: {payload}\n\n"


@app.post("/v1/chat/stream")
def chat_stream(payload: Dict[str, Any]) -> StreamingResponse:
    message = (payload.get("message") or "").strip()
    session_id = payload.get("session_id")

    if not message:
        raise HTTPException(status_code=400, detail="missing message")

    session_id, session = _get_session(session_id)

    def generate() -> Iterator[bytes]:
        yield _sse("meta", {"session_id": session_id}).encode("utf-8")
        for ev in agent.run_stream(task=message, session=session):
            et = ev.get("type") or "message"
            yield _sse(et, ev).encode("utf-8")
        yield _sse("done", {"ok": True}).encode("utf-8")

    headers = {
        "Cache-Control": "no-cache",
        "Connection": "keep-alive",
        "X-Accel-Buffering": "no",
    }
    return StreamingResponse(generate(), media_type="text/event-stream", headers=headers)


if __name__ == "__main__":
    import uvicorn

    host = os.getenv("WORKER_HOST", "0.0.0.0")
    port = int(os.getenv("WORKER_PORT", "8000"))
    uvicorn.run("worker:app", host=host, port=port, reload=True)
