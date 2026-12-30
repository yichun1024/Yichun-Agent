# Java → Python 对齐矩阵

状态说明：✅ 已完成并有测试覆盖；🟡 已完成核心逻辑、外部依赖需配置后联调；⬜ 规划中/需外部服务。

## 1. 智能体与编排

| Java 能力 | Python 模块 | 状态 |
|---|---|---|
| 9 个 ReAct 智能体（Master / 差旅单 / 规划 / 审核 / 预订 / 信息 / 报销 / 洞察 / 意图识别） | `agent/subagents/` + `agent/intent/` | ✅ 核心 7 个智能体 + L3 意图识别；`subjective_assessor` 以审核引擎替代 |
| QueryRewritingAgent | `agent/pipeline.py::QueryRewriter` | ✅ 条件触发（L1/L2 未命中才触发） |
| 三层意图识别 L1/L2/L3 + 短路 | `agent/intent/rules.py` / `vector.py` / `router.py` | ✅ |
| 多意图计划 | `agent/runtime/plan.py` + `ChatService._dispatch` | ✅ |
| 单意图直跳准入（按目标 Agent 状态性 S0） | `agent/pipeline.py::AgentPipeline._route` | ✅ 默认关闭，可配置开启；上下文指代词直接拒绝直跳 |
| Agent 执行流水线 | `agent/pipeline.py` + `application/chat.py` | ✅ |
| 生命周期 Hook 链 | `agent/runtime/hooks.py` + `hooks_builtin.py` | ✅ ProgressNotifier / TokenUsage(接入指标) / DynamicTimeInjection / ExecutionLogger，已全部在 AgentFactory 装配 |
| 对话标题自动生成、推荐问题 | `application/insights.py` + `api/chat.py` | ✅ 首轮规则标题；`POST /api/chat/{id}/title` LLM 重生成；`GET /api/chat/{id}/suggestions` LLM + 规则兜底 |
| A2A 协议（Agent Card + JSON-RPC 任务） | `api/a2a.py` + `application/a2a.py` | ✅ `message/send`、`tasks/get`、失败任务落状态；SSE 流式 A2A 暂未实现 |

## 2. 工具与技能

| Java 能力 | Python 模块 | 状态 |
|---|---|---|
| 差旅单 CRUD 工具 | `agent/tools/travel_tools.py`（create/list/submit/cancel/conflicts） | ✅ |
| 政策精确查询与校验 | `query_travel_policy` / `check_travel_policy` + `application/policy.py` | ✅ 9 档规则（3 职级区间 × 3 城市等级） |
| 行程冲突检测 | `application/conflict.py` + `check_travel_order_conflicts` | ✅ 时间重叠 + 跨城衔接时长 |
| 往返规划引擎（4 类代表方案） | `agent/tools/planner.py` | ✅ |
| 六维客观审核引擎 | `agent/tools/review.py` | ✅ 每次审核产出 6 个维度 CheckResult |
| 用户交互 HITL（ask_user） | `agent/tools/travel_tools.py` + SSE `user_interaction` + `/respond` | ✅ 挂起/恢复/超时字段 |
| 预订读写工具 | `query_booking_records` / `cancel_booking_record` + `application/bookings.py` | ✅ |
| 外部预订结果落库（BookingPersistenceHook） | `application/bookings.py::BookingService.record_external` | ✅ 幂等 |
| 报销工具（生成报销单草稿） | `create_reimbursement_draft` | ✅ 重复发票拦截 |
| 工具级熔断 | `agent/runtime/toolkit.py` + `infrastructure/resilience.py` | ✅ 已接入 Toolkit：可配置监控工具、OPEN 快速失败、半开探测恢复、指标计数 |
| Skill 加载与 shell 执行（tuniu-cli/flight-manager/flyai/rolling-go-hotel/reimbursement/html-plan） | `agent/skills.py` + `resources/skills/` | 🟡 白名单执行器与加载器完成；真实 CLI 需外部安装与凭证 |
| API Key 动态注入 | `SkillShellExecutor.inject_key` + `core/security.py` AES-GCM | ✅ |
| 天气 MCP（6 白名单工具） | `agent/mcp.py` + `query_weather`（未配置时降级） | 🟡 客户端完成；需配置 `GOGO_WEATHER_MCP_ENDPOINT` |
| orizn-visa MCP | `agent/mcp.py` | 🟡 通用 HTTP 客户端；stdio 进程客户端待接入 |
| 3 个 RAG 知识库（景点/政策/准则） | `agent/knowledge/` + `resources/dataset/` | ✅ 离线可跑，DashScope embedding 可配置 |
| 长期用户记忆 | `application/memory.py` + `user_memory` 表 + `/api/memories` | ✅ 本地规则抽取/召回注入/管理接口；百炼外部记忆端点仍为预留配置 |

## 3. 接口与数据

| Java 能力 | Python 接口 | 状态 |
|---|---|---|
| 登录/登出/用户信息 | `/api/auth/login` `/logout` `/info` | ✅ JWT + 可撤销；登录失败次数锁定 |
| 管理员审批/钉钉回调 | `/api/admin/approvals` `/api/callback/dingtalk/approval` | ✅ 幂等事件去重 |
| 差旅单 / 我的差旅 / 行程 HTML | `/api/orders` `/api/my-travel/*` | ✅ |
| 预订 / 偏好 | `/api/bookings` `/api/preferences` | ✅ |
| 会话与消息、反馈、标题、推荐追问 | `/api/chat/conversations` `/api/chat/{id}/messages` `/messages/{id}/feedback` `/title` `/suggestions` | ✅ |
| SSE 对话、打断、交互恢复 | `POST /api/chat/{session_id}` `/interrupt` `/respond` | ✅ 事件类型：message/thinking/progress/agent-switch/user_interaction/done 等；支持 `Last-Event-ID` 续传 |
| 长期记忆管理 | `/api/memories` | ✅ 新增能力（Java 版无） |
| A2A 发现与调用 | `/.well-known/agent-card.json` `/api/a2a` | ✅ 新增能力（Java 版无） |
| 管理运维 | `/api/admin/audit-logs` `/api/admin/runtime` `/api/admin/knowledge/search` | ✅ 新增能力 |
| 12 张业务表 | `infrastructure/tables.py` + Alembic `0001_baseline` / `0002_user_memory` | ✅ 11 张业务表 + knowledge_chunk + audit_log + user_memory |
| 健康检查/指标 | `/health/live` `/health/ready` `/metrics` | ✅ |

## 4. 企业级增补

- 统一响应体 `{code,message,data,request_id}` 与错误码；请求 ID 与访问日志中间件
- 敏感信息脱敏（日志 processor + 响应字段）、安全响应头、CORS 白名单
- 每 IP 固定窗口限流（全局 + 敏感路径更严格）、登录失败锁定、429 统一响应带 `Retry-After`
- 工具熔断已接入运行时，`/api/admin/runtime` 可查看熔断状态；`/metrics` 记录工具调用 ok/error/blocked 与 LLM token
- SSE 事件环形缓冲与断线续传；应用停机时取消运行中的 agent 任务
- 结构化 JSON 日志、Prometheus 指标、OpenTelemetry 扩展点预留
- 长期记忆（抽取 → 存储 → 召回注入）与 A2A 协议（Agent Card + JSON-RPC 任务）
- 四层测试（单元/契约/集成/E2E 标记）+ CI 质量门禁 + 多阶段 Docker 镜像
