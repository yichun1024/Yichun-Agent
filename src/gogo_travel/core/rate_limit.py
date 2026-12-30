"""Fixed-window rate limiting backed by the cache port (Redis or in-process memory)."""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from gogo_travel.core.errors import ErrorCode, error_payload
from gogo_travel.core.logging import get_logger

logger = get_logger("gogo.rate_limit")

EXEMPT_PREFIXES: tuple[str, ...] = ("/health", "/metrics", "/docs", "/redoc", "/openapi.json")


@dataclass(frozen=True)
class RateLimitDecision:
    allowed: bool
    limit: int
    remaining: int
    retry_after: int


class FixedWindowRateLimiter:
    """Best-effort fixed-window counter. Atomicity relies on the cache backend (single-process memory is exact)."""

    def __init__(
        self,
        cache: Any,
        *,
        limit: int,
        window_seconds: int,
        prefix: str = "rl",
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.cache = cache
        self.limit = max(1, limit)
        self.window_seconds = max(1, int(window_seconds))
        self.prefix = prefix
        self._clock = clock

    def _window(self) -> int:
        return int(self._clock() // self.window_seconds)

    def _retry_after(self) -> int:
        return max(1, self.window_seconds - int(self._clock() % self.window_seconds))

    async def check(self, key: str) -> RateLimitDecision:
        cache_key = f"{self.prefix}:{key}:{self._window()}"
        raw = await self.cache.get(cache_key)
        current = int(raw or 0)
        if current >= self.limit:
            return RateLimitDecision(False, self.limit, 0, self._retry_after())
        current += 1
        await self.cache.set(cache_key, current, ttl=self.window_seconds)
        return RateLimitDecision(True, self.limit, max(0, self.limit - current), self._retry_after())


def client_ip(scope: Any, *, trust_proxy: bool = False) -> str:
    if trust_proxy:
        for name, value in scope.get("headers") or []:
            if name == b"x-forwarded-for":
                first = value.decode("latin-1").split(",")[0].strip()
                if first:
                    return first
    client = scope.get("client")
    return str(client[0]) if client else "unknown"


class RateLimitMiddleware:
    """ASGI middleware enforcing a global per-IP budget plus stricter budgets on sensitive paths."""

    def __init__(self, app: Any, *, settings: Any, cache: Any) -> None:
        self.app = app
        self.settings = settings
        self.enabled = bool(settings.rate_limit_enabled)
        self.trust_proxy = bool(settings.rate_limit_trust_proxy)
        self.global_limiter = FixedWindowRateLimiter(
            cache,
            limit=settings.rate_limit_requests,
            window_seconds=settings.rate_limit_window_seconds,
            prefix="rl:global",
        )
        self.strict_limiter = FixedWindowRateLimiter(
            cache,
            limit=settings.rate_limit_strict_requests,
            window_seconds=settings.rate_limit_window_seconds,
            prefix="rl:strict",
        )
        self.strict_prefixes = tuple(settings.rate_limit_strict_paths)

    @staticmethod
    def _exempt(path: str) -> bool:
        return any(path == prefix or path.startswith(prefix + "/") for prefix in EXEMPT_PREFIXES)

    def _strict_prefix(self, path: str) -> str | None:
        for prefix in self.strict_prefixes:
            if path == prefix or path.startswith(prefix.rstrip("/") + "/"):
                return prefix
        return None

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if not self.enabled or scope["type"] != "http" or scope.get("method") == "OPTIONS":
            await self.app(scope, receive, send)
            return
        path = str(scope.get("path") or "")
        if self._exempt(path):
            await self.app(scope, receive, send)
            return

        ip = client_ip(scope, trust_proxy=self.trust_proxy)
        decision = await self.global_limiter.check(ip)
        if decision.allowed:
            prefix = self._strict_prefix(path)
            if prefix is not None:
                strict_decision = await self.strict_limiter.check(f"{ip}:{prefix}")
                if not strict_decision.allowed:
                    decision = strict_decision

        if decision.allowed:
            await self.app(scope, receive, send)
            return

        logger.warning("rate_limited", path=path, client=ip, limit=decision.limit)
        payload = error_payload(ErrorCode.RATE_LIMITED, "请求过于频繁，请稍后再试")
        payload["data"] = {"retry_after": decision.retry_after}
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        await send(
            {
                "type": "http.response.start",
                "status": 429,
                "headers": [
                    (b"content-type", b"application/json; charset=utf-8"),
                    (b"retry-after", str(decision.retry_after).encode("ascii")),
                    (b"x-ratelimit-limit", str(decision.limit).encode("ascii")),
                    (b"x-ratelimit-remaining", b"0"),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body})
