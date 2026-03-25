# Code-Agent-Mini (AI Agent + C++ Gateway + C++ Rate Limiter)

一个面向后端/平台工程（Cloud-Native）面试展示的 **最小可运行 AI Agent 系统**：

- **Gateway（C++ / Drogon）**：统一对外入口（同步 + SSE 流式），前置限流，转发到 Worker
- **Rate Limiter（C++）**：高性能 sidecar（token-bucket + 线程池 + keep-alive）
- **Worker（Python / FastAPI）**：承载 Agent 逻辑（ReAct）、工具调用、LLM 请求

对外只暴露一个 API：`Gateway`，更贴近真实平台化落地方式。

---

## 架构

```
Client
  |
  |  HTTP / SSE
  v
C++ Gateway (Drogon)
  |  (1) /v1/allow: 先限流
  v
C++ Rate Limiter (sidecar)
  |
  |  (2) /v1/chat 或 /v1/chat/stream: 再转发
  v
Python Worker (FastAPI)
  |
  v
LLM Provider (OpenAI-compatible)
```

- **同步接口**：Gateway `POST /api/chat` -> Worker `POST /v1/chat` -> 返回 JSON
- **流式接口（SSE）**：Gateway `POST /api/chat/stream` -> Worker `POST /v1/chat/stream` -> Gateway 转发 SSE
- **限流策略**：Gateway 在转发前调用 Rate Limiter `/v1/allow`，命中返回 `429`

---

## 目录结构（关键部分）

- `worker.py`：FastAPI Worker（`/v1/chat` & `/v1/chat/stream`）
- `cpp_gateway/`：C++ Gateway（Drogon + libcurl，`/api/chat` & `/api/chat/stream`）
- `cpp_rate_limiter/`：C++ Rate Limiter（HTTP server，`/v1/allow`）
- `MyAgent/`：Agent 内核（ReAct、工具系统、LLM client）
- `docker-compose.yml`：三服务编排（推荐启动方式）

---

## 快速开始（Docker Compose）

### 1) 准备 `.env`

在项目根目录创建 `.env`（**不要提交到 git**）：

```bash
OPENAI_API_KEY=YOUR_KEY
OPENAI_BASE_URL=https://api.deepseek.com
OPENAI_MODEL=deepseek-chat

# 可选：控制 Agent 行为的其他配置（若项目内已有读取逻辑）
# ...
```

### 2) 启动

```bash
docker compose up --build
```

对外入口：
- Gateway：`http://127.0.0.1:9001`

> 说明：为避免宿主机端口冲突，compose 默认只映射 gateway 到宿主机；worker/limiter 仅在 compose 内网提供服务。

---

## API（对外：Gateway）

### 健康检查

```bash
curl -sS http://127.0.0.1:9001/api/health
```

### 同步 Chat

```bash
curl -sS -X POST http://127.0.0.1:9001/api/chat \
  -H 'Content-Type: application/json' \
  -d '{
    "session_id":"smoke",
    "message":"按协议输出：请只输出一行，内容为 FINAL: OK"
  }'
```

### 流式 Chat（SSE）

```bash
curl -N -X POST http://127.0.0.1:9001/api/chat/stream \
  -H 'Content-Type: application/json' \
  -d '{
    "session_id":"smoke2",
    "message":"按协议输出：请只输出一行，内容为 FINAL: OK"
  }'
```

你会看到类似事件流：`meta / plan / model / final / done`。

---

## 演示：SSE 生成代码（生成-落盘-验证）

### Demo 1：生成脚本 demo_hello.py

```bash
curl -N -X POST http://127.0.0.1:9001/api/chat/stream \
  -H 'Content-Type: application/json' \
  -d '{
    "session_id":"interview-sse-demo-1",
    "message":"请为我生成一个完整的 Python 文件 demo_hello.py 的内容（只输出代码，不要解释）：\n1) 支持命令行参数 name；没有则从 stdin 读；没有输入则默认 world\n2) 输出：Hello, <name>!\n3) 提供 main() 和 __main__ 入口\n4) 代码要符合 PEP8\n"
  }'
```

> 注意：目前工具落盘发生在 worker 容器内（用于演示平台化执行）。如果你希望落盘到宿主机目录，可在 README 后续章节中扩展 volume 映射。

### Demo 2：生成小模块 + unittest，并在容器内跑测试

1) 触发生成（SSE）：

```bash
curl -N -X POST http://127.0.0.1:9001/api/chat/stream \
  -H 'Content-Type: application/json' \
  -d '{
    "session_id":"interview-sse-unittest-1",
    "message":"请用工具在当前工作目录生成两个文件：\n\n1) my_math.py：实现 add(a: int, b: int) -> int 与 div(a: float, b: float) -> float（b==0 抛 ValueError）\n2) test_my_math.py：使用 unittest，至少 5 个测试用例覆盖 add/div 的正常与异常路径\n3) 最后输出 FINAL: done\n"
  }'
```

2) 在 worker 容器内运行测试：

```bash
docker compose exec -T worker python3 -m unittest -q
```

---

## 限流验证（429）

Rate Limiter 由 compose 环境变量控制（见 `docker-compose.yml`）：

- `RATE_LIMIT_RPS`
- `RATE_LIMIT_BURST`

你可以并发请求触发 `429`：

```bash
seq 1 30 | xargs -I{} -P 30 curl -s -o /dev/null -w "%{http_code}\n" \
  -X POST http://127.0.0.1:9001/api/chat \
  -H 'Content-Type: application/json' \
  -d '{"session_id":"rl-{}","message":"输出 FINAL: OK"}'
```

---

## 常见问题

### 1) 为什么只对外暴露 gateway？

这是一种常见的“平台化”切分：
- 入口层（C++ gateway）负责限流、鉴权、路由、聚合、观测等
- 执行层（worker）负责业务/Agent/LLM

### 2) 为什么我的宿主机看不到生成的文件？

当前工具落盘发生在 worker 容器内工作目录，用于强调“远端执行/沙箱执行”的平台思路。
如需同步到宿主机，可在 compose 中为 worker 加 volume：`.:/workspace` 并统一工作目录。

### 3) docker compose 提示 version obsolete

新版本 compose 已忽略 `version` 字段；不影响运行。

---

## License

TBD
