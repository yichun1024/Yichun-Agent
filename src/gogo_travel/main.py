"""Application factory."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from gogo_travel import __version__
from gogo_travel.api.health import router as health_router
from gogo_travel.core.errors import register_exception_handlers
from gogo_travel.core.logging import configure_logging, get_logger
from gogo_travel.core.middleware import AccessLogMiddleware, RequestIdMiddleware, SecurityHeadersMiddleware
from gogo_travel.core.settings import Settings, get_settings

logger = get_logger(__name__)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings)

    app = FastAPI(
        title=settings.app_name,
        version=__version__,
        debug=settings.debug,
        docs_url="/docs",
        redoc_url=None,
    )
    app.state.settings = settings

    # Order matters: last added = outermost.
    app.add_middleware(SecurityHeadersMiddleware)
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
    app.include_router(health_router)
    logger.info("app_created", app=settings.app_name, environment=settings.environment, version=__version__)
    return app


app = create_app()
