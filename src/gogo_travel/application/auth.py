"""Authentication service: login, token issuing and user info."""

from __future__ import annotations

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from gogo_travel.core.errors import AppError
from gogo_travel.core.security import create_access_token, verify_password
from gogo_travel.core.settings import Settings
from gogo_travel.infrastructure.repositories import UserRepository


class AuthService:
    def __init__(self, session: AsyncSession, settings: Settings, cache: Any | None = None) -> None:
        self.users = UserRepository(session)
        self.settings = settings
        self.cache = cache

    @staticmethod
    def _failure_key(username: str) -> str:
        return f"login_fail:{username.strip().lower()}"

    async def login(self, username: str, password: str) -> dict[str, Any]:
        failure_key = self._failure_key(username)
        if self.cache is not None:
            failures = await self.cache.get(failure_key)
            if isinstance(failures, int) and failures >= self.settings.login_max_failures:
                raise AppError.rate_limited("登录失败次数过多，请稍后再试")
        account = await self.users.get_account_by_username(username)
        if account is None or not verify_password(password, account.password_hash):
            if self.cache is not None:
                failures = await self.cache.get(failure_key)
                previous = failures if isinstance(failures, int) else 0
                await self.cache.set(failure_key, previous + 1, ttl=self.settings.login_lockout_seconds)
            raise AppError.unauthorized("用户名或密码错误")
        if self.cache is not None:
            await self.cache.delete(failure_key)
        token = create_access_token(
            account.user_id,
            role=account.role.value,
            secret=self.settings.jwt_secret,
            expires_minutes=self.settings.jwt_expire_minutes,
            extra={"username": account.username},
        )
        return {
            "token": token,
            "token_type": "Bearer",
            "expires_in": self.settings.jwt_expire_minutes * 60,
            "user": {
                "user_id": account.user_id,
                "username": account.username,
                "real_name": account.real_name,
                "role": account.role.value,
            },
        }

    async def user_info(self, user_id: str) -> dict[str, Any]:
        account = await self.users.get_account(user_id)
        if account is None:
            raise AppError.not_found("用户不存在")
        profile = await self.users.get_profile(user_id)
        return {
            "user_id": account.user_id,
            "username": account.username,
            "real_name": account.real_name,
            "role": account.role.value,
            "profile": profile.model_dump() if profile else None,
        }
