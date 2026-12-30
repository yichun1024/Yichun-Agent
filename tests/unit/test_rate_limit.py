"""Tests for rate limiting middleware, fixed-window limiter and login lockout."""

from __future__ import annotations

from fastapi.testclient import TestClient

from gogo_travel.core.rate_limit import FixedWindowRateLimiter
from gogo_travel.core.settings import Settings
from gogo_travel.infrastructure.cache import MemoryCache
from gogo_travel.main import create_app
from tests.conftest import login


def _settings(tmp_path, **overrides) -> Settings:
    base = {
        "_env_file": None,
        "environment": "test",
        "database_url": f"sqlite+aiosqlite:///{tmp_path.as_posix()}/rl.db",
        "data_dir": str(tmp_path / "data"),
        "jwt_secret": "test-secret-key",
        "cache_backend": "memory",
        "seed_on_startup": True,
        "dashscope_api_key": "",
    }
    base.update(overrides)
    return Settings(**base)  # type: ignore[arg-type]


async def test_fixed_window_limiter_counts_and_resets() -> None:
    now = [1000.0]
    limiter = FixedWindowRateLimiter(MemoryCache(), limit=2, window_seconds=10, clock=lambda: now[0])

    first = await limiter.check("client-a")
    second = await limiter.check("client-a")
    third = await limiter.check("client-a")
    assert (first.allowed, first.remaining) == (True, 1)
    assert (second.allowed, second.remaining) == (True, 0)
    assert third.allowed is False and third.remaining == 0 and third.retry_after == 10

    other = await limiter.check("client-b")
    assert other.allowed is True

    now[0] += 10
    after_window = await limiter.check("client-a")
    assert after_window.allowed is True and after_window.remaining == 1


async def test_rate_limit_middleware_global_strict_and_exempt(tmp_path) -> None:
    settings = _settings(
        tmp_path,
        rate_limit_requests=5,
        rate_limit_strict_requests=2,
        rate_limit_strict_paths=["/api/chat"],
        rate_limit_window_seconds=60,
        seed_on_startup=False,
    )
    with TestClient(create_app(settings)) as client:
        # health endpoints are exempt from rate limiting
        for _ in range(5):
            assert client.get("/health/live").status_code == 200

        # strict path: 2 requests allowed, 3rd rejected with unified envelope
        assert client.post("/api/chat/s1", json={"message": "hi", "stream": False}).status_code == 401
        assert client.post("/api/chat/s1", json={"message": "hi", "stream": False}).status_code == 401
        blocked = client.post("/api/chat/s1", json={"message": "hi", "stream": False})
        assert blocked.status_code == 429
        payload = blocked.json()
        assert payload["code"] == 42900
        assert "频繁" in payload["message"]
        assert payload["data"]["retry_after"] >= 1
        assert payload["request_id"]
        assert int(blocked.headers["retry-after"]) >= 1
        assert blocked.headers["x-ratelimit-remaining"] == "0"

        # other paths use the global budget (3 consumed so far: 2 strict calls + 1 rejected strict call)
        assert client.get("/api/not-exist").status_code == 404
        assert client.get("/api/not-exist").status_code == 404
        assert client.get("/api/not-exist").status_code == 429


async def test_rate_limit_middleware_can_be_disabled(tmp_path) -> None:
    settings = _settings(tmp_path, rate_limit_enabled=False, rate_limit_requests=1, seed_on_startup=False)
    with TestClient(create_app(settings)) as client:
        for _ in range(5):
            assert client.get("/api/not-exist").status_code == 404


async def test_login_lockout_after_repeated_failures(tmp_path) -> None:
    settings = _settings(tmp_path, login_max_failures=3, login_lockout_seconds=300)
    with TestClient(create_app(settings)) as client:
        for _ in range(3):
            bad = client.post("/api/auth/login", json={"username": "alice", "password": "wrong"})
            assert bad.status_code == 401
        locked = client.post("/api/auth/login", json={"username": "alice", "password": "alice123"})
        assert locked.status_code == 429
        assert locked.json()["code"] == 42900
        # other accounts are unaffected
        assert login(client, "bob", "bob123")


async def test_login_success_resets_failure_counter(tmp_path) -> None:
    settings = _settings(tmp_path, login_max_failures=3, login_lockout_seconds=300)
    with TestClient(create_app(settings)) as client:
        for _ in range(2):
            assert client.post("/api/auth/login", json={"username": "alice", "password": "wrong"}).status_code == 401
        assert login(client, "alice", "alice123")
        for _ in range(2):
            assert client.post("/api/auth/login", json={"username": "alice", "password": "wrong"}).status_code == 401
        assert login(client, "alice", "alice123")
