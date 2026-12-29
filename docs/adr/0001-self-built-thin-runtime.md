# ADR-0001：自研薄 Agent 运行时，不绑定第三方框架

- 状态：已采纳
- 日期：2026-12-29

## 背景

原 GoGo 系统基于多 Agent 协作实现了大量定制能力：多轮 ReAct、生命周期 Hook 链、工具级熔断、HITL 挂起/恢复、执行中断与跨节点广播、Plan 进度推送、技能正文折叠、动态时间注入等。这些能力对可控性、可测性与成本非常敏感。

## 决策

Python 版不把 LangChain / LangGraph / LlamaIndex / AgentScope Python 当作内核，而是实现 `gogo_travel.agent.runtime`：

- `ReActAgent`：有界推理循环、工具调用解析、挂起/恢复、取消；
- `Toolkit`：Pydantic 参数校验、JSON Schema 生成、工具分组与启停；
- `HookChain`：pre/post 扩展点，内置进度推送、持久化、熔断、压缩等 Hook；
- `EventBus`：按会话订阅的类型化事件，直接映射 SSE；
- `LLMClient` / `SessionStore` / `Tool` 均为端口，可替换为任意实现。

## 后果

- 正面：行为完全可控、无框架升级破坏、单测可用 Fake 驱动全链路、易做评测与回归。
- 负面：需要自行维护循环与并发细节（超时、取消、死循环保护），由协议测试与黄金用例兜底。
- 未来：如需接入其它框架，实现 `LLMClient` 或在外层包装即可，不渗透核心代码。
