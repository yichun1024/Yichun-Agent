# 架构说明

## 1. 定位

Yichun-Agent 是 GoGo 多 Agent 差旅助手的 Python 企业级实现：对外提供兼容前端 SSE 协议的 HTTP 服务，对内以「薄 ReAct 运行时 + Port/Adapter」组织智能体、工具、技能、知识库与业务能力。

## 2. 分层

```
api/            FastAPI 路由、鉴权依赖、SSE 端点（不写业务逻辑）
application/    应用服务：会话编排、差旅单、审批、预订、偏好、政策
agent/          智能体域
  runtime/      ReAct 循环、Toolkit、Hook、事件总线、会话、Plan、注册表
  intent/       L1 规则 / L2 向量 / L3 LLM 意图识别与路由融合
  pipeline.py   意图 → 改写 → 调度（直跳或 Master）总编排
  subagents/    业务智能体（Master / 差旅单 / 规划 / 审核 / 预订 / 信息 / 报销 …）
  tools/        工具函数（政策、冲突、规划、审核、订单、预订、交互）
  knowledge/    RAG 知识库（解析、分块、向量化、检索）
  skills/       Skill 加载与受控 shell 执行
infrastructure/ SQLAlchemy 模型与仓库、Redis、LLM 客户端、MinIO、MCP
domain/         实体、枚举、端口协议（不依赖框架）
core/           配置、日志、上下文、异常、响应、脱敏、安全
observability/  指标与追踪
```

依赖方向：`api → application → agent → domain`，`infrastructure → domain`。任何反向依赖视为架构违规。

## 3. 核心链路

```
POST /api/chat/{session_id}
  → 鉴权依赖 → 会话/消息落库 → AgentPipeline
      → L1 规则 / L2 向量（命中即短路）
      → 未命中：QueryRewritingAgent → L1/L2/L3
      → 单意图高置信 + 直跳开关开启 + 目标 Agent 上下文自足 → 子智能体
      → 否则：MasterAgent（子智能体注册为工具）
  → 事件总线 → SSE 事件流 → 前端
  → 每轮 Hook（进度、持久化、token 统计、熔断…）
```

## 4. 数据与配置

- 11 张业务/会话表 + `knowledge_chunk`、`audit_log` 扩展表，统一 SQLAlchemy 2 async；开发默认 SQLite，生产可用 MySQL 8（`GOGO_DATABASE_URL`）。
- 配置全部来自环境变量（`GOGO_` 前缀），`Settings` 启动时校验；密钥不入库。
- LLM 默认走 DashScope OpenAI 兼容接口，所有调用经 `LLMClient` 端口，可注入 Fake。

## 5. 约定

- 提交信息遵循 Conventional Commits，每个提交页脚带 `Step: Sxx`。
- 新功能必须带单元测试；外部 HTTP 用 `respx` / Fake 模拟；集成测试标记 `@pytest.mark.integration`。
- 所有对外响应使用 `{code, message, data, request_id}` 统一封装（SSE 事件除外）。
- 敏感字段输出前经 `mask_value` 脱敏；日志由 processor 自动脱敏。
