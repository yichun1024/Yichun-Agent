"""Tests for security primitives, cache, circuit breaker and object storage."""

from __future__ import annotations

import time

import fakeredis.aioredis
import pytest

from gogo_travel.core.errors import AppError
from gogo_travel.core.security import (
    create_access_token,
    decode_access_token,
    decrypt_secret,
    encrypt_secret,
    hash_password,
    verify_password,
)
from gogo_travel.core.settings import Settings
from gogo_travel.infrastructure.cache import MemoryCache, RedisCache
from gogo_travel.infrastructure.resilience import CircuitBreaker, CircuitState
from gogo_travel.infrastructure.storage import LocalObjectStorage, create_storage


def test_password_hash_and_verify() -> None:
    hashed = hash_password("s3cret!")
    assert hashed != "s3cret!"
    assert verify_password("s3cret!", hashed) is True
    assert verify_password("wrong", hashed) is False
    assert verify_password("x", "") is False


def test_jwt_roundtrip_and_tamper() -> None:
    token = create_access_token("u_001", role="ADMIN", secret="unit-secret", expires_minutes=5)
    payload = decode_access_token(token, secret="unit-secret")
    assert payload["sub"] == "u_001"
    assert payload["role"] == "ADMIN"
    with pytest.raises(AppError) as exc:
        decode_access_token(token + "tampered", secret="unit-secret")
    assert exc.value.status_code == 401


def test_jwt_expired() -> None:
    token = create_access_token("u_001", secret="unit-secret", expires_minutes=-1)
    with pytest.raises(AppError):
        decode_access_token(token, secret="unit-secret")


def test_aes_gcm_roundtrip_and_wrong_key() -> None:
    encrypted = encrypt_secret("sk-my-secret-key", key="master-key")
    assert "sk-my-secret-key" not in encrypted
    assert decrypt_secret(encrypted, key="master-key") == "sk-my-secret-key"
    with pytest.raises(AppError):
        decrypt_secret(encrypted, key="other-key")


async def test_memory_cache() -> None:
    cache = MemoryCache()
    await cache.set("k", {"a": 1}, ttl=60)
    assert await cache.get("k") == {"a": 1}
    await cache.delete("k")
    assert await cache.get("k") is None


async def test_redis_cache_with_fakeredis() -> None:
    client = fakeredis.aioredis.FakeRedis(decode_responses=True)
    cache = RedisCache(client=client)
    await cache.set("k", {"hello": "世界"}, ttl=30)
    assert await cache.get("k") == {"hello": "世界"}


class _BrokenRedis:
    async def get(self, key: str):
        raise ConnectionError("redis down")

    async def set(self, *args, **kwargs):
        raise ConnectionError("redis down")

    async def delete(self, *args, **kwargs):
        raise ConnectionError("redis down")


async def test_redis_cache_degrades_to_memory() -> None:
    cache = RedisCache(client=_BrokenRedis())
    await cache.set("k", "v", ttl=10)
    assert await cache.get("k") == "v"


def test_circuit_breaker_lifecycle() -> None:
    now = {"t": 0.0}
    breaker = CircuitBreaker(
        "weather", failure_threshold=2, cooldown_seconds=10, max_cooldown_seconds=40, clock=lambda: now["t"]
    )
    assert breaker.state == CircuitState.CLOSED
    assert breaker.allow() is True
    breaker.record_failure()
    assert breaker.allow() is True
    breaker.record_failure()
    assert breaker.state == CircuitState.OPEN
    assert breaker.allow() is False
    # half-open after cooldown
    now["t"] = 10.0
    assert breaker.allow() is True
    assert breaker.state == CircuitState.HALF_OPEN
    # failed probe reopens with doubled cooldown
    breaker.record_failure()
    assert breaker.allow() is False
    now["t"] = 25.0
    assert breaker.allow() is False
    now["t"] = 30.0
    assert breaker.allow() is True
    breaker.record_success()
    assert breaker.state == CircuitState.CLOSED
    assert breaker.allow() is True


def test_circuit_breaker_backoff_capped() -> None:
    now = {"t": 0.0}
    breaker = CircuitBreaker(
        "x", failure_threshold=1, cooldown_seconds=10, max_cooldown_seconds=25, clock=lambda: now["t"]
    )
    breaker.record_failure()
    for _ in range(5):
        now["t"] += 1000.0
        assert breaker.allow() is True
        breaker.record_failure()
    assert breaker._current_cooldown <= 25
    assert time.monotonic() > 0


async def test_local_object_storage(tmp_path) -> None:
    storage = LocalObjectStorage(tmp_path / "objects")
    key = await storage.put_text("plans/o1/v1.html", "<h1>行程</h1>")
    assert key == "plans/o1/v1.html"
    assert await storage.get_text("plans/o1/v1.html") == "<h1>行程</h1>"
    assert await storage.get_text("missing.html") is None
    await storage.delete("plans/o1/v1.html")
    assert await storage.get_text("plans/o1/v1.html") is None


def test_create_storage_defaults_to_local(tmp_path) -> None:
    settings = Settings(_env_file=None, storage_backend="local", data_dir=str(tmp_path))
    storage = create_storage(settings)
    assert isinstance(storage, LocalObjectStorage)
