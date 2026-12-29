"""Cache adapters: in-process TTL cache and Redis cache with graceful fallback."""

from __future__ import annotations

import json
from typing import Any

import redis.asyncio as aioredis
from cachetools import TTLCache

from gogo_travel.core.logging import get_logger

logger = get_logger(__name__)


class MemoryCache:
    def __init__(self, maxsize: int = 4096, default_ttl: int = 300) -> None:
        self._cache: TTLCache[str, Any] = TTLCache(maxsize=maxsize, ttl=default_ttl)

    async def get(self, key: str) -> Any:
        return self._cache.get(key)

    async def set(self, key: str, value: Any, ttl: int = 300) -> None:
        self._cache[key] = value

    async def delete(self, key: str) -> None:
        self._cache.pop(key, None)

    async def aclose(self) -> None:
        return None


class RedisCache:
    """JSON cache backed by Redis, degrading to MemoryCache when Redis is unavailable."""

    def __init__(self, client: Any | None = None, redis_url: str = "redis://localhost:6379/0") -> None:
        self._client = client or aioredis.from_url(redis_url, decode_responses=True, socket_timeout=2)
        self._fallback = MemoryCache()
        self._degraded = False

    async def aclose(self) -> None:
        closer = getattr(self._client, "aclose", None)
        if closer is not None:
            await closer()

    async def get(self, key: str) -> Any:
        if not self._degraded:
            try:
                raw = await self._client.get(key)
                return json.loads(raw) if raw is not None else None
            except Exception as exc:  # noqa: BLE001
                logger.warning("redis_cache_degraded", error=str(exc))
                self._degraded = True
        return await self._fallback.get(key)

    async def set(self, key: str, value: Any, ttl: int = 300) -> None:
        if not self._degraded:
            try:
                await self._client.set(key, json.dumps(value, ensure_ascii=False, default=str), ex=ttl)
                return
            except Exception as exc:  # noqa: BLE001
                logger.warning("redis_cache_degraded", error=str(exc))
                self._degraded = True
        await self._fallback.set(key, value, ttl)

    async def delete(self, key: str) -> None:
        if not self._degraded:
            try:
                await self._client.delete(key)
            except Exception:  # noqa: BLE001
                self._degraded = True
        await self._fallback.delete(key)
