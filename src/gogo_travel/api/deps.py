"""FastAPI dependencies: database session, current user and role guards."""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from gogo_travel.core.errors import AppError
from gogo_travel.core.security import decode_access_token
from gogo_travel.domain.enums import Role


@dataclass
class AuthUser:
    user_id: str
    username: str
    role: Role
    jti: str


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    async with request.app.state.db.session() as session:
        yield session


def _extract_token(request: Request) -> str:
    header = request.headers.get("Authorization") or ""
    token = header.strip()
    if token.lower().startswith("bearer "):
        token = token[7:].strip()
    if not token:
        token = request.headers.get("X-Token", "").strip()
    return token


async def get_current_user(request: Request) -> AuthUser:
    token = _extract_token(request)
    if not token:
        raise AppError.unauthorized("请先登录")
    settings = request.app.state.settings
    payload = decode_access_token(token, secret=settings.jwt_secret)
    jti = str(payload.get("jti", ""))
    cache = getattr(request.app.state, "cache", None)
    if cache is not None and jti and await cache.get(f"revoked:{jti}"):
        raise AppError.unauthorized("登录已失效，请重新登录")
    return AuthUser(
        user_id=str(payload["sub"]),
        username=str(payload.get("username", "")),
        role=Role(payload.get("role", "USER")),
        jti=jti,
    )


async def require_admin(user: AuthUser = Depends(get_current_user)) -> AuthUser:
    if user.role != Role.ADMIN:
        raise AppError.forbidden("需要管理员权限")
    return user


async def optional_user(request: Request) -> AuthUser | None:
    try:
        return await get_current_user(request)
    except AppError:
        return None
