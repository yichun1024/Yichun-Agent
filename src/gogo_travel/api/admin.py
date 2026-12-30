"""Admin observability endpoints: audit logs, runtime status and knowledge search."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from gogo_travel import __version__
from gogo_travel.agent.knowledge.service import KNOWLEDGE_BASES
from gogo_travel.agent.subagents.factory import AgentFactory
from gogo_travel.api.deps import AuthUser, get_session, require_admin
from gogo_travel.core.errors import AppError
from gogo_travel.core.response import ok, page
from gogo_travel.infrastructure.chat_repositories import AuditRepository

router = APIRouter(prefix="/api/admin", tags=["admin"])


@router.get("/audit-logs")
async def audit_logs(
    action: str | None = Query(default=None, max_length=64),
    user_id: str | None = Query(default=None, max_length=64),
    page_num: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    session: AsyncSession = Depends(get_session),
    _: AuthUser = Depends(require_admin),
) -> dict:
    items, total = await AuditRepository(session).list_filtered(
        action=action, user_id=user_id, page=page_num, page_size=page_size
    )
    return ok(page(items, total, page_num, page_size))


@router.get("/runtime")
async def runtime_status(
    request: Request,
    _: AuthUser = Depends(require_admin),
) -> dict:
    app = request.app
    settings = app.state.settings
    factory = getattr(app.state.chat_service, "factory", None)
    knowledge = getattr(app.state, "knowledge", None)
    return ok(
        {
            "version": __version__,
            "environment": settings.environment,
            "agents": AgentFactory.describe_agents(),
            "runtime": {
                "direct_dispatch_enabled": settings.direct_dispatch_enabled,
                "max_iterations": settings.agent_max_iterations,
                "running_executions": app.state.executions.count(),
                "tool_circuit_breaker_enabled": settings.tool_cb_enabled,
                "circuit_breakers": factory.breaker_status() if factory is not None else {},
                "longterm_memory_enabled": settings.longterm_memory_enabled,
                "rate_limit_enabled": settings.rate_limit_enabled,
            },
            "knowledge": knowledge.stats() if knowledge is not None else {},
            "cache_backend": settings.cache_backend,
            "metrics_enabled": settings.metrics_enabled,
            "llm": {
                "configured": bool(settings.dashscope_api_key),
                "model": settings.llm_model,
                "fast_model": settings.llm_fast_model,
            },
            "integrations": {
                "storage_backend": settings.storage_backend,
                "weather_mcp": bool(settings.weather_mcp_endpoint),
                "longterm_memory_endpoint": bool(settings.longterm_memory_endpoint),
            },
        }
    )


@router.get("/knowledge/search")
async def knowledge_search(
    request: Request,
    q: str = Query(min_length=1, max_length=200),
    kb: str = Query(default="attractions"),
    top_k: int = Query(default=4, ge=1, le=20),
    _: AuthUser = Depends(require_admin),
) -> dict:
    if kb not in KNOWLEDGE_BASES:
        raise AppError.bad_request(f"未知知识库: {kb}，可选: {', '.join(KNOWLEDGE_BASES)}")
    knowledge = getattr(request.app.state, "knowledge", None)
    results = await knowledge.retrieve(kb, q, top_k=top_k) if knowledge is not None else []
    return ok({"kb": kb, "query": q, "available": list(KNOWLEDGE_BASES), "results": results})
