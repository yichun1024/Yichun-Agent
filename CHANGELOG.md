# Changelog

All notable changes to this project are documented here. Format follows Keep a Changelog.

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
