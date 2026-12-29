"""Health endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Request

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
