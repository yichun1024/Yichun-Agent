"""Authentication endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from gogo_travel.api.deps import AuthUser, get_current_user, get_session
from gogo_travel.api.schemas import LoginRequest
from gogo_travel.application.auth import AuthService
from gogo_travel.core.context import get_request_id
from gogo_travel.core.response import ok
from gogo_travel.infrastructure.chat_repositories import AuditRepository

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.post("/login")
async def login(payload: LoginRequest, request: Request, session: AsyncSession = Depends(get_session)) -> dict:
    service = AuthService(session, request.app.state.settings, cache=request.app.state.cache)
    result = await service.login(payload.username, payload.password)
    await AuditRepository(session).add(
        action="auth.login",
        user_id=result["user"]["user_id"],
        resource="/api/auth/login",
        request_id=get_request_id(),
    )
    return ok(result)


@router.post("/logout")
async def logout(request: Request, user: AuthUser = Depends(get_current_user)) -> dict:
    settings = request.app.state.settings
    if user.jti:
        await request.app.state.cache.set(f"revoked:{user.jti}", True, ttl=settings.jwt_expire_minutes * 60)
    return ok({"logged_out": True})


@router.get("/info")
async def info(
    request: Request, user: AuthUser = Depends(get_current_user), session: AsyncSession = Depends(get_session)
) -> dict:
    service = AuthService(session, request.app.state.settings)
    return ok(await service.user_info(user.user_id))
