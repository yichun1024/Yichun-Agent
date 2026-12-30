"""Application factory."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Response
from fastapi.middleware.cors import CORSMiddleware

from gogo_travel import __version__
from gogo_travel.agent.bootstrap import build_pipeline
from gogo_travel.agent.knowledge.service import KnowledgeBase, load_bundled_knowledge
from gogo_travel.agent.knowledge.tools import register_knowledge_tools
from gogo_travel.agent.runtime.events import EventBus
from gogo_travel.agent.runtime.registry import ExecutionRegistry
from gogo_travel.api.a2a import router as a2a_router
from gogo_travel.api.admin import router as admin_router
from gogo_travel.api.approvals import router as approvals_router
from gogo_travel.api.auth import router as auth_router
from gogo_travel.api.bookings import router as bookings_router
from gogo_travel.api.chat import router as chat_router
from gogo_travel.api.health import router as health_router
from gogo_travel.api.memories import router as memories_router
from gogo_travel.api.orders import my_travel_router
from gogo_travel.api.orders import router as orders_router
from gogo_travel.application.a2a import A2AService
from gogo_travel.application.chat import ChatService
from gogo_travel.core.errors import register_exception_handlers
from gogo_travel.core.logging import configure_logging, get_logger
from gogo_travel.core.middleware import AccessLogMiddleware, RequestIdMiddleware, SecurityHeadersMiddleware
from gogo_travel.core.rate_limit import RateLimitMiddleware
from gogo_travel.core.settings import Settings, get_settings
from gogo_travel.infrastructure.cache import MemoryCache, RedisCache
from gogo_travel.infrastructure.db import Database
from gogo_travel.infrastructure.llm import DashScopeLLMClient, HashEmbedder
from gogo_travel.infrastructure.seed import seed_defaults
from gogo_travel.infrastructure.storage import create_storage
from gogo_travel.observability.metrics import MetricsMiddleware, metrics_response

logger = get_logger(__name__)


def _ensure_sqlite_dir(url: str, data_dir: str) -> None:
    if not url.startswith("sqlite") or ":memory:" in url:
        return
    # relative sqlite path like sqlite+aiosqlite:///./data/gogo.db
    raw = url.split("///")[-1]
    if raw.startswith("./"):
        target = Path(raw).parent
    else:
        target = Path(raw).parent
    if str(target) not in ("", "."):
        target.mkdir(parents=True, exist_ok=True)
    Path(data_dir).mkdir(parents=True, exist_ok=True)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings)
    _ensure_sqlite_dir(settings.database_url, settings.data_dir)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        db: Database = app.state.db
        await db.create_all()
        if settings.seed_on_startup:
            await seed_defaults(db)
        knowledge_report = await load_bundled_knowledge(app.state.knowledge, settings.dataset_dir)
        logger.info("knowledge_loaded", report=knowledge_report)
        logger.info("app_started", environment=settings.environment, version=__version__)
        try:
            yield
        finally:
            await app.state.executions.shutdown()
            llm_close = getattr(app.state.llm, "aclose", None)
            if llm_close is not None:
                await llm_close()
            await app.state.cache.aclose()
            await db.dispose()
            logger.info("app_stopped")

    app = FastAPI(
        title=settings.app_name,
        version=__version__,
        debug=settings.debug,
        docs_url="/docs",
        redoc_url=None,
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.db = Database(settings.database_url, echo=settings.db_echo)
    app.state.cache = RedisCache(redis_url=settings.redis_url) if settings.cache_backend == "redis" else MemoryCache()
    app.state.llm = DashScopeLLMClient(settings)
    app.state.storage = create_storage(settings)
    embedder = app.state.llm if settings.dashscope_api_key else HashEmbedder(dim=256)
    app.state.knowledge = KnowledgeBase(embedder)
    app.state.bus = EventBus()
    app.state.executions = ExecutionRegistry()
    app.state.a2a = A2AService()
    app.state.pipeline = build_pipeline(settings, app.state.llm)
    app.state.chat_service = ChatService(
        db=app.state.db,
        settings=settings,
        llm=app.state.llm,
        pipeline=app.state.pipeline,
        bus=app.state.bus,
        storage=app.state.storage,
        executions=app.state.executions,
        extra_tool_registrars={
            "knowledge": lambda toolkit, _deps: register_knowledge_tools(toolkit, app.state.knowledge)
        },
    )

    # Order matters: last added = outermost.
    app.add_middleware(SecurityHeadersMiddleware)
    if settings.rate_limit_enabled:
        app.add_middleware(RateLimitMiddleware, settings=settings, cache=app.state.cache)
    if settings.metrics_enabled:
        app.add_middleware(MetricsMiddleware)
    app.add_middleware(AccessLogMiddleware)
    app.add_middleware(RequestIdMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["x-request-id"],
    )

    register_exception_handlers(app)

    @app.get("/metrics", include_in_schema=False)
    async def metrics() -> Response:
        return metrics_response()

    app.include_router(health_router)
    app.include_router(auth_router)
    app.include_router(orders_router)
    app.include_router(my_travel_router)
    app.include_router(approvals_router)
    app.include_router(bookings_router)
    app.include_router(memories_router)
    app.include_router(chat_router)
    app.include_router(a2a_router)
    app.include_router(admin_router)
    logger.info("app_created", app=settings.app_name, environment=settings.environment, version=__version__)
    return app


app = create_app()
