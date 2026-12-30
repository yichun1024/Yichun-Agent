# Yichun-Agent

Yichun-Travel-Agent 多Agent智能行程管家,是学习Hollis亮哥的项目进行 Python 实现演化，并会持续优化演进 ：**FastAPI + 自研薄 ReAct 运行时 + 分层领域架构 + 全链路可观测**。

> 独立 Python 实现，提示词、示例数据；所有密钥通过环境变量注入，`.env` 不入库。

## ✨ 核心能力

- **多 Agent 协作**：Master 总协调，差旅单管理、行程规划、六维审核、预订执行、信息查询、报销 6 个子智能体；Master 通过 `subAgent` 工具委派并整合结果。
- **分层意图路由**：规则 → 向量 → LLM，命中即短路；查询改写条件触发；直跳按目标智能体状态性（S0）准入，默认走 Master，可配置开启（见 ADR-0002）。
- **确定性规划与审核**：`plan_itinerary` 输出 经济 / 舒适 / 时效 / 均衡 四类方案；`review_itinerary` 做完整性、时间、出发目的地、预算、偏好、路径六维客观审核。
- **RAG 知识库**：景点 xlsx、差旅政策 docx、出行准则 docx 三类语料，中文友好分块 + 混合检索（词面重叠 + 向量余弦），以工具形式接入 Info 智能体。
- **流式体验**：SSE 推送 `thinking / progress / message / agent-switch / user_interaction / done` 等事件，支持打断、HITL 挂起恢复与 `Last-Event-ID` 断线续传（已完成任务直接重放、运行中任务挂载续流）。
- **会话智能增强**：首轮自动生成标题（规则兜底，`POST /api/chat/{id}/title` 可由快模型重生成）；`GET /api/chat/{id}/suggestions` 结合智能体与最近对话推荐 3 个追问（LLM + 规则兜底）。
- **长期记忆**：`user_memory` 表保存用户档案与偏好（常住城市、职级、偏好、忌口、默认要求），每轮自动抽取并在下一轮注入系统提示词，支持 `/api/memories` 增删查。
- **A2A 协议**：公开 Agent Card（`/.well-known/agent-card.json`）与需鉴权的 JSON-RPC `POST /api/a2a`（`message/send`、`tasks/get`），可被其它智能体或外部编排系统调用。
- **企业级治理**：JWT 鉴权 + RBAC、AES-GCM 密钥加密、敏感信息脱敏、每 IP 限流与登录失败锁定、工具级熔断（已接入 Toolkit，可配置监控工具）、缓存降级、幂等回写、审计日志。
- **可观测**：JSON 结构化日志（request_id 贯穿、agent 执行耗时与 token 用量）、Prometheus 指标（HTTP/LLM token/工具调用）、`/health/live` & `/health/ready`，以及管理员运维接口（审计查询、运行时状态、知识库检索）。
- **可测试**：单元 + API/SSE 契约 + SQLite 仓储测试，外部依赖全部可注入 Fake，CI 质量门禁。

## 🧱 架构

```text
React 前端 / API 客户端
        │  HTTP + SSE
        ▼
FastAPI (api/)  ── 鉴权依赖 / SSE / 统一响应与异常
        ▼
application/    ChatService、OrderService、PolicyService、BookingService、AuthService、A2AService、MemoryService、ConversationInsights
        ▼
agent/
  pipeline.py   意图识别 → 条件改写 → 直跳判定 / 多意图计划 / Master 路由
  runtime/      ReActAgent · Toolkit · HookChain · EventBus · SessionManager · PlanNotebook · Registry
  intent/       规则 / 向量 / LLM / 融合路由
  subagents/    AgentFactory + Master + 6 个子智能体 + PromptLoader
  tools/        差旅单 / 政策 / 冲突 / 规划 / 审核 / 预订 / HITL / 报销
  knowledge/    xlsx/docx 加载 → 分块 → 向量化 → 混合检索 → 检索工具
  skills.py     Skill 加载 + 白名单 shell 执行（超时/截断/密钥注入）
  mcp.py        MCP Streamable HTTP JSON-RPC 客户端（白名单 + 优雅降级）
        ▼
infrastructure/ SQLAlchemy async + Alembic · Redis/内存缓存 · DashScope 客户端 · MinIO/本地存储
domain/         实体、枚举、端口（不依赖框架）
core/           配置、日志、上下文、异常、响应、脱敏、安全、限流
```

## 🛠 技术栈

| 层面 | 选型 |
|---|---|
| 运行时 | Python 3.12+、uv |
| Web | FastAPI、Uvicorn、StreamingResponse(SSE) |
| 校验/配置 | Pydantic v2、pydantic-settings（`GOGO_` 前缀） |
| 数据 | SQLAlchemy 2 async（SQLite / MySQL）、Alembic、aiosqlite |
| 缓存/会话 | 内存 TTL 缓存 / Redis（可切换，自动降级） |
| LLM | DashScope OpenAI 兼容接口（chat / tool calls / stream / embeddings），tenacity 风格重试 |
| RAG | openpyxl、python-docx、自研分块与混合检索 |
| 安全 | PyJWT、bcrypt、AES-GCM（cryptography）、自研脱敏 |
| 可观测 | structlog、prometheus-client |
| 质量 | pytest、pytest-asyncio、respx、fakeredis、ruff、mypy、pre-commit |

## 🚀 快速开始

```bash
uv sync
cp .env.example .env                 # 至少要填 GOGO_DASHSCOPE_API_KEY 才能调用真实模型
uv run python -m uvicorn gogo_travel.main:app --host 0.0.0.0 --port 8605
# 打开 http://localhost:8605/docs
```

无需任何外部服务即可启动：默认 SQLite，启动自动建表、写入演示账号与 9 条差旅政策规则。

**演示账号**：`admin / admin123`（管理员）、`alice / alice123`（P7，常驻北京）、`bob / bob123`（P5，常驻成都）。

### 试一下对话（需配置 `GOGO_DASHSCOPE_API_KEY`）

```bash
TOKEN=$(curl -s -X POST http://localhost:8605/api/auth/login \
  -H "Content-Type: application/json" \
  -d '{"username":"alice","password":"alice123"}' | python -c "import sys,json;print(json.load(sys.stdin)['data']['token'])")

curl -N -X POST http://localhost:8605/api/chat/sess-demo \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"message":"帮我查一下上海的住宿标准","stream":true}'
```

## 🔌 主要接口

| 分类 | 接口 |
|---|---|
| 认证 | `POST /api/auth/login`、`POST /api/auth/logout`、`GET /api/auth/info` |
| 对话 | `POST /api/chat/{session_id}`（SSE/非流式）、`POST /api/chat/{session_id}/interrupt`、`POST /api/chat/respond` |
| 会话 | `GET /api/chat/conversations`、`GET /api/chat/{id}/messages`、`PATCH/DELETE /api/chat/{id}`、`POST /api/chat/messages/{id}/feedback`、`POST /api/chat/{id}/title`、`GET /api/chat/{id}/suggestions` |
| 长期记忆 | `GET/POST /api/memories`、`DELETE /api/memories/{id}`、`DELETE /api/memories` |
| A2A | `GET /.well-known/agent-card.json`、`POST /api/a2a`（JSON-RPC：`message/send`、`tasks/get`） |
| 差旅单 | `POST/GET /api/orders`、`GET/PATCH /api/orders/{id}`、`POST /api/orders/{id}/submit`、`POST /api/orders/{id}/cancel` |
| 我的差旅 | `GET /api/my-travel/orders`、`GET /api/my-travel/plan-html/{order_id}`、`POST /api/my-travel/bookings/{id}/cancel` |
| 审批 | `GET /api/approvals`、`GET /api/admin/approvals`、`POST /api/admin/approvals/{id}/decision`、`POST /api/callback/dingtalk/approval` |
| 预订/偏好 | `GET /api/bookings`、`POST /api/bookings/{id}/cancel`、`GET/POST /api/preferences`、`GET /api/preferences/options` |
| 运维 | `GET /health/live`、`GET /health/ready`、`GET /metrics` |
| 管理（需 ADMIN） | `GET /api/admin/audit-logs`、`GET /api/admin/runtime`、`GET /api/admin/knowledge/search` |

统一响应体：`{"code": 0, "message": "success", "data": ..., "request_id": "..."}`；SSE 事件为 `event: <type>` + JSON `data`（含 `type/session_id/data/seq/ts`）。

## 🧪 质量门禁

```bash
make lint     # ruff check + format check
make type     # mypy src
make test     # pytest（不依赖外部服务）
make cov      # 覆盖率
uv run python scripts/eval_intent.py   # 离线意图评测（L1 不泄漏 / L2 召回）
```

> Windows 下若 `uv run mypy` 出现 trampoline 报错，请使用 `uv run python -m mypy src`（Makefile 已按此方式配置）。

## 🐳 容器化

```bash
docker compose up -d --build     # api + mysql + redis + minio（SQLite 演示可只起 api）
```

## 📁 目录结构

```text
src/gogo_travel/
├── main.py            # create_app()、依赖装配、lifespan
├── core/              # 配置、日志、上下文、异常、响应、脱敏、安全、ID
├── domain/            # 实体、枚举、端口协议
├── api/               # 路由：auth/chat/orders/approvals/bookings/memories/a2a/admin/health
├── application/       # 应用服务：chat/orders/policy/conflict/bookings/auth/insights/memory/a2a
├── agent/
│   ├── runtime/       # ReAct、Toolkit、Hook、EventBus、Session、Plan、Registry
│   ├── intent/        # L1 规则、L2 向量、L3 LLM、融合路由
│   ├── pipeline.py    # 意图 → 改写 → 调度决策
│   ├── subagents/     # AgentFactory、AgentSpec、各智能体
│   ├── tools/         # 差旅单、政策、规划、审核、预订、HITL
│   ├── knowledge/     # 语料加载、分块、混合检索、检索工具
│   ├── skills.py      # Skill 加载与白名单 shell 执行
│   └── mcp.py         # MCP HTTP JSON-RPC 客户端
├── infrastructure/    # DB/ORM/仓储、LLM、缓存、存储、熔断、种子数据
└── observability/     # Prometheus 指标
resources/             # prompts / skills / dataset / city-tier.yml / intent-seed.yml
tests/                 # 单元、API/SSE 测试与测试替身
docs/                  # 架构、对齐矩阵、ADR、运维手册
```

## 📚 文档

- [架构说明](docs/architecture.md)
- [Java → Python 对齐矩阵](docs/api-parity.md)
- [运维手册](docs/runbook.md)
- [ADR-0001 自研薄运行时](docs/adr/0001-self-built-thin-runtime.md)
- [ADR-0002 意图路由与直跳准入](docs/adr/0002-intent-routing-and-direct-dispatch.md)
- [ADR-0003 运行时加固与能力扩展（v1.1）](docs/adr/0003-runtime-hardening-and-extensions.md)
- [CHANGELOG](CHANGELOG.md)
