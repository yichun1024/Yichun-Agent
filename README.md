# Yichun-Agent

GoGo 多 Agent 智能差旅助手的 Python 企业级实现：FastAPI + 自研薄 ReAct 运行时 + 分层领域架构 + 全链路可观测。

> 本项目为独立 Python 实现，代码与文档均为原创；不包含任何第三方课程资料或私有密钥。所有密钥通过环境变量注入，`.env` 不入库。

## 特性

- **多 Agent 协作**：MasterAgent 协调差旅单管理、行程规划、六维审核、预订、信息问答、报销等子智能体
- **分层意图路由**：L1 规则 → L2 向量 → L3 LLM，命中即短路；按目标智能体状态性决定是否直跳
- **流式体验**：SSE 推送 message / thinking / progress / plan / travel_data / user_interaction 等事件
- **Human-in-the-Loop**：工具级挂起/恢复、超时清理、幂等响应
- **企业级治理**：JWT 鉴权 + RBAC、敏感信息脱敏、AES-GCM 密钥存储、工具熔断、幂等、审计日志
- **可观测**：结构化 JSON 日志、request_id 全链路、Prometheus 指标、OpenTelemetry 预留
- **可测试**：单元 / 集成 / 契约 / 端到端四层测试，外部依赖可注入 Fake

## 快速开始

```bash
uv sync
cp .env.example .env          # 填入 DASHSCOPE_API_KEY 等配置
uv run uvicorn gogo_travel.main:app --port 8605
# 打开 http://localhost:8605/docs
```

开发门禁：

```bash
make lint      # ruff check + ruff format --check
make type      # mypy
make test      # 单元测试（不依赖外部服务）
```

## 目录结构

```text
src/gogo_travel/
├── main.py            # create_app()
├── core/              # 配置、日志、上下文、异常、响应、脱敏、安全
├── domain/            # 实体、枚举、端口
├── api/               # FastAPI 路由
├── application/       # 应用服务
├── agent/
│   ├── runtime/       # ReAct、Toolkit、Hook、事件总线、会话、Plan
│   ├── intent/        # L1/L2/L3 意图识别
│   ├── subagents/     # 各业务智能体
│   ├── tools/         # 工具实现
│   └── knowledge/     # RAG 知识库
├── infrastructure/    # LLM、数据库、缓存、存储
└── observability/     # 指标与追踪
resources/             # prompts / skills / dataset / 规则配置
tests/                 # 单元、集成、契约、端到端测试
docs/                  # 架构、ADR、运维手册
```

## 文档

- [架构说明](docs/architecture.md)
- [架构决策记录](docs/adr/)
- [Java → Python 对齐矩阵](docs/api-parity.md)

## License

Private learning project. All rights reserved.
