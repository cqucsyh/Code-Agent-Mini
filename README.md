# Code-Agent-Mini (AI Agent + C++ Gateway + C++ Rate Limiter)

一个用于后端/平台工程（cloud-native）面试展示的 **三服务架构 AI Agent**：

- **Gateway（C++ / Drogon）**：对外统一入口（同步 + SSE 流式），前置限流，转发到 Worker。
- **Worker（Python / FastAPI）**：承载 Agent 推理与工具执行（文件/代码分析/执行等）。
- **Rate Limiter（C++ sidecar）**：高性能令牌桶限流服务（线程池、分片锁、keep-alive、严格 HTTP/JSON 解析）。

> 目标：在保持“Web-only API 服务”的同时，用 C++ 组件展示系统级能力（性能/并发/鲁棒性），并提供可 docker-compose 一键启动的演示。

---

## Architecture

```
                 +-----------------------------+
Client (curl/web) |  C++ Gateway (Drogon)      |
  HTTP + SSE  --->|  /api/chat /api/chat/stream|
                  |  - call rate limiter       |
                  |  - forward to worker       |
                  +--------------+--------------+
                                 |
                                 | HTTP
                                 v
                  +-----------------------------+
                  |  Python Worker (FastAPI)    |
                  |  /v1/chat /v1/chat/stream   |
                  |  - React-style Agent        |
                  |  - tool execution           |
                  +--------------+--------------+
                                 |
                                 | HTTP
                                 v
                  +-----------------------------+
                  |  C++ Rate Limiter Sidecar   |
                  |  POST /v1/allow             |
                  |  token bucket + concurrency |
                  +-----------------------------+
```

- **Gateway 负责平台侧能力**：统一入口、SSE 转发、限流、错误隔离。
- **Worker 专注业务/推理**：Agent 的 run / run_stream 以及工具调用。
- **Rate Limiter 独立演进**：高性能、可压测、可复用。

---

## Quick Start (Docker Compose)

### 0) Prepare `.env`

在项目根目录创建 `.env`（**不要提交到 GitHub**），至少包含：

- `OPENAI_API_KEY`
- `OPENAI_BASE_URL`（例如 DeepSeek compatible）
- `OPENAI_MODEL`

示例（仅示意）：

```bash
OPENAI_API_KEY=sk-xxxx
OPENAI_BASE_URL=https://api.deepseek.com
OPENAI_MODEL=deepseek-chat
```

### 1) Start

```bash
docker compose up --build
```

默认对外暴露 **Gateway**：

- Gateway: `http://127.0.0.1:9001`

> 说明：为了避免宿主机端口冲突，compose 里将容器内 9000 映射到宿主机 9001。

### 2) Health

```bash
curl -sS http://127.0.0.1:9001/api/health
```

Expected:

```json
{"ok": true}
```

---

## API

### Sync Chat

- `POST /api/chat`

```bash
curl -sS -X POST http://127.0.0.1:9001/api/chat \
  -H 'Content-Type: application/json' \
  -d '{"session_id":"smoke","message":"按协议输出：请只输出一行，内容为 FINAL: OK"}'
```

### Streaming Chat (SSE)

- `POST /api/chat/stream`

```bash
curl -N -X POST http://127.0.0.1:9001/api/chat/stream \
  -H 'Content-Type: application/json' \
  -d '{"session_id":"smoke2","message":"按协议输出：请只输出一行，内容为 FINAL: OK"}'
```

你会看到 SSE 事件，如：`meta / plan / model / final / done`。

---

## Demo: “Agent writes code” via SSE

下面演示一个面试展示常用的“边想边写”：让 Agent 生成一个小模块 + 单元测试（unittest），并在容器内运行测试完成闭环。

### 1) Trigger generation (SSE)

```bash
curl -N -X POST http://127.0.0.1:9001/api/chat/stream \
  -H 'Content-Type: application/json' \
  -d '{
    "session_id":"interview-sse-demo",
    "message":"请用工具在当前工作目录生成两个文件：1) my_math.py 实现 add(a:int,b:int)->int 与 div(a:float,b:float)->float，b==0 抛 ValueError；2) test_my_math.py 使用 unittest，至少 5 个用例覆盖 add/div 与除零异常；最后输出 FINAL: done"
  }'
```

### 2) Verify tests inside worker container

```bash
docker compose exec -T worker python3 -m unittest -q
```

Expected:

```
Ran 5 tests in ...
OK
```

---

## Configuration

### Gateway

- `WORKER_URL` (default `http://worker:8001` in compose)
- `RATE_LIMITER_URL` (default `http://cpp-rate-limiter:8081` in compose)
- `GATEWAY_HTTP_TIMEOUT_MS` (default `30000`)

### Rate Limiter

Compose 默认示例：

- `RATE_LIMIT_RPS=5`
- `RATE_LIMIT_BURST=10`
- `RATE_LIMIT_THREADS=8`

---

## Repo Layout

- `cpp_gateway/`：C++ API Gateway（Drogon + libcurl，支持 SSE 转发）
- `cpp_rate_limiter/`：C++ 限流 sidecar（token bucket + 线程池）
- `worker.py`：FastAPI Worker（/v1/chat + /v1/chat/stream）
- `MyAgent/`：Agent 核心实现（工具注册、LLM client、会话等）
- `docker-compose.yml`：三服务编排

---

## Troubleshooting

- **端口占用**：Gateway 使用宿主机 `9001`。若仍冲突，可修改 `docker-compose.yml` 中 gateway 的端口映射。
- **API key 泄漏风险**：确保 `.env` 被 `.gitignore` 忽略，不要提交到 GitHub。
- **首次构建慢**：Gateway 镜像安装依赖较多（Drogon 依赖链）。构建成功后会走缓存。

---

## License

MIT (or your preferred license)
