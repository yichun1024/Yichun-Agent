"""Health endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text

from gogo_travel import __version__
from gogo_travel.core.response import ok

router = APIRouter(prefix="/health", tags=["health"])


@router.get("/live")
async def live(request: Request) -> dict:
    settings = request.app.state.settings
    return ok({"status": "ok", "service": settings.app_name, "version": __version__})


@router.get("")
async def health(request: Request) -> dict:
    settings = request.app.state.settings
    return ok({"status": "ok", "service": settings.app_name, "version": __version__})


@router.get("/ready")
async def ready(request: Request) -> JSONResponse:
    checks: dict[str, str] = {}
    try:
        async with request.app.state.db.session() as session:
            await session.execute(text("SELECT 1"))
        checks["database"] = "ok"
    except Exception:  # noqa: BLE001
        checks["database"] = "error"
    payload = ok({"status": "ok" if all(v == "ok" for v in checks.values()) else "degraded", "checks": checks})
    status_code = 200 if payload["data"]["status"] == "ok" else 503
    return JSONResponse(status_code=status_code, content=payload)
