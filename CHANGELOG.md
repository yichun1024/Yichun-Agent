# Changelog

All notable changes to this project are documented here. Format follows Keep a Changelog.

## [1.1.0] - 2026-12-30

### Added
- **Runtime wiring**: `Toolkit` now enforces a shared `CircuitBreakerRegistry` for configured tools (open-circuit fast fail, half-open probe recovery, blocked metric); AgentFactory assembles `DynamicTimeInjectionHook` and `ExecutionLoggerHook` and feeds token/tool metrics through `RuntimeMetrics`; ReAct progress events include tool `elapsed_ms` and error details
- **Security**: per-IP fixed-window rate limiting middleware (global + stricter `/api/chat` & `/api/auth/login`, 429 envelope with `Retry-After`, health/metrics/docs exemptions, optional proxy trust) and per-account login failure lockout with success reset
- **Reliability**: bounded per-session SSE history with `Last-Event-ID` replay, resume of running tasks, replay-only reconnect for completed runs, stale-cursor fallback; `ExecutionRegistry` done callbacks and `shutdown()` cancelling in-flight runs on shutdown
- **Conversation insights**: deterministic first-turn title derivation, `POST /api/chat/{session_id}/title` LLM regeneration with sanitization/fallback, `GET /api/chat/{session_id}/suggestions` LLM JSON parsing with agent-aware rule fallback; title returned in `ChatResult` and `done` events
- **Long-term memory**: `user_memory` table + Alembic `0002_user_memory`, `MemoryRepository` (dedupe/reactivate/soft delete), rule-based `extract_memories`, recall injection into agent system prompts, automatic post-turn extraction, `/api/memories` CRUD and clear, `GOGO_LONGTERM_MEMORY_ENABLED` / prompt limit settings
- **A2A protocol**: public `/.well-known/agent-card.json` (and legacy `agent.json`), authenticated `POST /api/a2a` JSON-RPC 2.0 with `message/send` and `tasks/get`, context reuse, bounded task store, standard JSON-RPC error codes, failed-task snapshots
- **Admin observability**: `GET /api/admin/audit-logs` (action/user filters + pagination), `GET /api/admin/runtime` (agents, runtime flags, breaker states, knowledge stats, integration summary), `GET /api/admin/knowledge/search`
- **Tests**: 36 new tests (runtime wiring, rate limiting/login lockout, SSE resume/shutdown, titles/suggestions, memory, A2A, admin API); suite now 150+ passing

### Changed
- `CircuitBreakerRegistry` accepts an injectable clock for deterministic tests
- Default `GOGO_LONGTERM_MEMORY_ENABLED=true`; new rate-limit and circuit-breaker settings documented in `.env.example` and runbook
- Docs: README capability/endpoint/directory updates, parity matrix refreshed, ADR-0003 added

### Migrations
- `0002_user_memory`: creates `user_memory` (re-runnable with `checkfirst`, downgrade drops table)

## [1.0.0] - 2026-12-29

### Added
- **Engineering foundation**: uv + ruff + mypy + pytest + pre-commit, CI workflow, `.env.example`, Makefile
- **Core**: pydantic-settings config, structlog JSON logging with masking processor, contextvars request context, unified `{code,message,data,request_id}` envelope, error codes, ASGI middlewares (request id / access log / security headers), sensitive data masking
- **Data layer**: SQLAlchemy 2 async database, 13 ORM tables aligned with the Java schema + `knowledge_chunk` / `audit_log`, Alembic baseline, repositories for users/orders/approvals/policies/bookings/api-keys/chat/session/knowledge/audit/preferences
- **Adapters**: DashScope OpenAI-compatible client (chat, tool calls, SSE stream, batched embeddings, retries), AES-GCM + JWT + bcrypt security primitives, memory/Redis cache with degradation, tool circuit breaker with exponential backoff, local/MinIO object storage, docker-compose stack
- **Business APIs**: JWT auth with revocation, order lifecycle (draft/submit/approve/reject/cancel) with conflict detection, policy engine (level x city tier), admin approvals, idempotent DingTalk callback, bookings, preferences, my-travel aliases, plan HTML proxy, conversation/message/feedback endpoints
- **Agent runtime**: bounded ReAct loop with tool calling/cancellation/HITL suspend, Toolkit with JSON-schema validation, hook chain with fault isolation, typed EventBus → SSE, SessionManager with persistence, PlanNotebook, Agent/Execution registries, built-in hooks
- **Intent & pipeline**: L1 rule matcher, L2 vector matcher with externalized seed corpus, L3 LLM matcher with JSON fallback, conditional QueryRewriter, multi-intent plan, statefulness-based direct-dispatch gate (disabled by default, context-hint guard)
- **Agents & tools**: MasterAgent with `subAgent` tool, ItineraryManage / ItineraryPlan / ItineraryReview / Booking / Info / Reimbursement agents, prompt loader with fragments, planner engine (经济/舒适/时效/均衡), six-dimension review engine, policy/conflict/order/booking/user/HITL/reimbursement tools
- **RAG / skills / MCP**: xlsx & docx loaders, Chinese-friendly chunking, hybrid lexical+vector retrieval, three bundled knowledge bases with retrieval tools, skill loader + six skill definitions, allowlisted subprocess executor with timeout and key injection, MCP JSON-RPC HTTP client with whitelist
- **Chat service & SSE**: end-to-end orchestration, persistence, pending interactions, interrupt/respond routes
- **Observability & delivery**: Prometheus metrics middleware and `/metrics`, readiness probe, multi-stage non-root Dockerfile, runbook, parity matrix, ADRs, offline intent evaluation script
- **Tests**: 120+ unit/API/SSE tests with Fake LLM, respx and fakeredis mocks

## [0.6.0] - 2026-12-29
- Layered intent recognition and scheduling pipeline with golden cases

## [0.4.0] - 2026-12-29
- Business services and HTTP APIs (auth, orders, approvals, bookings, preferences, conversations)

## [0.3.0] - 2026-12-29
- External adapters: LLM, security, cache, resilience, storage

## [0.2.0] - 2026-12-29
- Domain models, async data layer and repositories

## [0.1.0] - 2026-12-29
- Initial engineering foundation
