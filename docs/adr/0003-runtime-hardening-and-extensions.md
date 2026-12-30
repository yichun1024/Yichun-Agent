# ADR-0003：运行时加固与能力扩展（v1.1）

- 状态：已采纳
- 日期：2026-12-30
- 背景：v1.0 完成 Java → Python 全链路迁移后，代码走查发现若干「已实现但未接线」的能力与体验缺口：工具熔断配置项存在但未接入 Toolkit、时间注入/执行日志 Hook 未装配、指标无工具计数、SSE 事件不可续传、对话标题与推荐问题为空白、长期记忆仅有配置项、缺少 A2A 与审计查询入口、无接口限流。

## 决策 1：把韧性能力装配进真实调用链

- `Toolkit` 接受 `CircuitBreakerRegistry`、`monitored_tools`、`metrics`：监控工具失败累计到阈值进入 OPEN，调用直接返回可读错误并计 `blocked`，冷却后半开探测成功即恢复 CLOSED；未列入监控的工具不受影响。
- `AgentFactory` 统一持有熔断注册表与 `RuntimeMetrics`，装配 `DynamicTimeInjectionHook`（当前时间作为独立系统消息，保持主提示词前缀稳定）与 `ExecutionLoggerHook`（结构化记录 agent 耗时与 token 用量）。
- 取舍：默认 `GOGO_TOOL_CB_ENABLED=false`，避免对本地工具误伤；生产可按 `GOGO_TOOL_CB_MONITORED` 精确圈定外部工具。

## 决策 2：限流与登录保护放在中间件与认证服务

- 采用固定窗口计数（缓存端口，Redis 或多进程内存），全局每 IP 300 次/分钟 + `/api/chat`、`/api/auth/login` 30 次/分钟；健康检查、指标、文档豁免。
- 登录失败按账号计数（默认 5 次锁定 5 分钟，成功即清零），与 IP 限流互补，防止撞库与暴力破解。
- 取舍：缓存端口暂无原子自增，分布式下为尽力而为限流；网关层限流仍建议保留。

## 决策 3：SSE 续传以事件序号为游标

- `EventBus` 为每个会话保留有界历史（默认 500 条、500 个会话 LRU），事件 `seq` 单调递增；客户端断线后用 `Last-Event-ID`（或 `last_event_id` 查询参数）重连。
- 运行中的任务：不新建执行，挂载到原任务并先重放缺口事件；已结束的任务：只重放后直接关闭，不重复触发模型；无历史或缺少终止事件：按新消息处理。
- 应用关闭时 `ExecutionRegistry.shutdown()` 取消仍在运行的执行，避免悬挂任务。

## 决策 4：长期记忆本地优先

- 新增 `user_memory` 表（用户 + 内容哈希唯一、软删除、来源与置信度），Alembic 迁移 `0002_user_memory`。
- 抽取采用确定性规则（常住城市、职级、偏好、忌口、默认要求、显式「记住」），不额外消耗 LLM 调用；召回取最近 N 条注入系统提示词的独立小节，保持主提示词稳定。
- `/api/memories` 提供管理接口，Chat 流程受 `GOGO_LONGTERM_MEMORY_ENABLED` 控制；外部百炼记忆端点继续保留为可选扩展。

## 决策 5：A2A 以最小可用协议面接入

- 公开 Agent Card 描述能力与 7 个智能体技能；`POST /api/a2a` 复用现有 JWT 鉴权，提供 `message/send` 与 `tasks/get`。
- 任务上下文 (`contextId`) 直接映射为会话 ID，从而复用多轮历史、HITL 与持久化；执行异常会落为 `failed` 任务而非协议崩溃；任务快照按 LRU 保留最近 1000 条（无状态部署可换 Redis）。
- 暂不实现 A2A 流式与推送通知，`capabilities.streaming=false` 如实声明。

## 决策 6：运维可观测补齐管理接口

- `/api/admin/audit-logs` 支持动作/用户过滤与分页；`/api/admin/runtime` 汇总 agent 目录、运行时开关、熔断状态、运行中执行数、知识库规模与集成配置（不泄露密钥）；`/api/admin/knowledge/search` 用于排查 RAG 召回效果。

## 影响

- 版本升至 1.1.0；新增 30 个测试（总计 150+），ruff / mypy 保持通过。
- 行为变化：所有对话系统提示词会追加当前时间系统消息与（有记忆时的）长期记忆小节；默认开启限流与本地记忆，可通过环境变量关闭。
