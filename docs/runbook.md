# 运维手册（Runbook）

## 1. 本地启动

```bash
uv sync
cp .env.example .env                  # 至少填入 GOGO_DASHSCOPE_API_KEY 才能调用真实模型
uv run python -m uvicorn gogo_travel.main:app --host 0.0.0.0 --port 8605 --reload
```

- 默认使用 SQLite（`data/gogo.db`），无需外部依赖；启动自动建表并写入演示账号与 9 条政策规则。
- 演示账号：`admin/admin123`（ADMIN）、`alice/alice123`（P7，北京）、`bob/bob123`（P5，成都）。

## 2. 依赖编排

```bash
docker compose up -d mysql redis minio
export GOGO_DATABASE_URL="mysql+aiomysql://root:root@127.0.0.1:3306/gogo_travel"
export GOGO_CACHE_BACKEND=redis
export GOGO_REDIS_URL="redis://127.0.0.1:6379/0"
export GOGO_STORAGE_BACKEND=minio
uv run python -m alembic upgrade head
```

> 说明：当前 `pyproject.toml` 未包含 MySQL 驱动；使用 MySQL 时请先 `uv add aiomysql`。

## 3. 环境变量（关键项）

| 变量 | 默认 | 说明 |
|---|---|---|
| `GOGO_ENVIRONMENT` | dev | 生产使用 prod |
| `GOGO_DATABASE_URL` | sqlite+aiosqlite:///./data/gogo.db | SQLAlchemy async URL |
| `GOGO_CACHE_BACKEND` | memory | `memory` / `redis` |
| `GOGO_DASHSCOPE_API_KEY` | 空 | 未配置时 L3/真实对话不可用 |
| `GOGO_LLM_MODEL` / `GOGO_LLM_FAST_MODEL` | qwen-plus / qwen-turbo | 主模型 / 快模型 |
| `GOGO_JWT_SECRET` | 开发值 | 生产务必更换 |
| `GOGO_ENCRYPTION_KEY` | 开发值 | API Key 加密密钥，生产务必更换 |
| `GOGO_DIRECT_DISPATCH_ENABLED` | false | 是否启用 S0 直跳（见 ADR-0002） |
| `GOGO_STORAGE_BACKEND` | local | local / minio |
| `GOGO_WEATHER_MCP_ENDPOINT` | 空 | 天气 MCP 地址；为空则天气工具优雅降级 |
| `GOGO_TOOL_CB_ENABLED` / `GOGO_TOOL_CB_MONITORED` | false / 天气类工具 | 工具熔断开关与监控工具名单 |
| `GOGO_RATE_LIMIT_REQUESTS` / `GOGO_RATE_LIMIT_STRICT_REQUESTS` | 300 / 30 | 每 IP 每分钟全局 / 敏感路径配额 |
| `GOGO_RATE_LIMIT_TRUST_PROXY` | false | 是否信任 `X-Forwarded-For`（仅在可信网关后开启） |
| `GOGO_LOGIN_MAX_FAILURES` / `GOGO_LOGIN_LOCKOUT_SECONDS` | 5 / 300 | 账号登录失败锁定阈值与冷却秒数 |
| `GOGO_LONGTERM_MEMORY_ENABLED` / `GOGO_LONGTERM_MEMORY_PROMPT_LIMIT` | true / 8 | 长期记忆开关与注入条数上限 |

## 4. 健康与监控

- 存活：`GET /health/live`；就绪：`GET /health/ready`（检查数据库连通，失败返回 503）
- 指标：`GET /metrics`（Prometheus 文本格式）；生产环境建议在网关层限制访问
- 日志：JSON 结构化输出，含 `request_id` / `session_id` / `user_id`，敏感值自动脱敏；`agent_executed` 记录耗时与 token 用量
- 管理接口（需 ADMIN token）：`GET /api/admin/runtime` 查看熔断状态/知识库规模/运行中执行数；`GET /api/admin/audit-logs` 查询审计；`GET /api/admin/knowledge/search?kb=attractions&q=外滩` 排查 RAG 召回
- SSE 续传：客户端断线后携带 `Last-Event-ID: <seq>` 重新 POST 同一会话即可重放缺口事件；运行中的任务会挂载续流而不会重复执行

## 5. 常见故障

| 现象 | 排查 |
|---|---|
| 对话返回「未配置 GOGO_DASHSCOPE_API_KEY」 | `.env` 未配置或未重启进程 |
| 接口返回 429 `code=42900` | 触发每 IP 限流：按 `Retry-After` 重试；调大 `GOGO_RATE_LIMIT_*`；登录被锁需等待冷却或由管理员清理 `login_fail:*` 缓存键 |
| 工具频繁返回「熔断保护中」 | 查看 `/api/admin/runtime` 的 `runtime.circuit_breakers`；确认外部依赖恢复后等待冷却半开探测，或调整 `GOGO_TOOL_CB_*` |
| SSE 没有 `done` 事件 | 查看日志 `unhandled_error` / `tool_failed`；确认客户端断开或超时 |
| 天气/资讯工具返回 unavailable | 未配置 MCP/第三方服务，属预期降级，不影响其它能力 |
| `uv run mypy` 报 trampoline 错误（Windows） | 使用 `uv run python -m mypy src` |
| 启动时提示数据库 locked | 确认没有重复启动多个实例占用同一 SQLite 文件 |

## 6. 发布与回滚

- 镜像：`docker build -t yichun-agent:v1.1.0 .`
- 升级到 v1.1.0 前执行 `uv run python -m alembic upgrade head`（新增 `user_memory` 表）
- 回滚：应用镜像回退到上一个 tag；数据库迁移使用 `alembic downgrade <rev>`；配置项通过环境变量热切换，无需改镜像。
