"""Shared pytest fixtures: app, TestClient and DB helpers."""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from gogo_travel.core.settings import Settings
from gogo_travel.main import create_app


@pytest.fixture
def app_settings(tmp_path) -> Settings:
    return Settings(
        _env_file=None,
        environment="test",
        database_url=f"sqlite+aiosqlite:///{tmp_path.as_posix()}/test.db",
        data_dir=str(tmp_path / "data"),
        jwt_secret="test-secret-key",
        jwt_expire_minutes=60,
        cache_backend="memory",
        seed_on_startup=True,
        dashscope_api_key="",
    )


@pytest.fixture
def app(app_settings: Settings):
    return create_app(app_settings)


@pytest.fixture
def client(app) -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client


def login(client: TestClient, username: str = "alice", password: str = "alice123") -> dict[str, str]:
    resp = client.post("/api/auth/login", json={"username": username, "password": password})
    assert resp.status_code == 200, resp.text
    token = resp.json()["data"]["token"]
    return {"Authorization": f"Bearer {token}"}


def run_db(app: Any, fn: Callable[[Any], Any]) -> Any:
    """Run a coroutine function against a fresh Database bound to the same SQLite file."""
    from gogo_travel.infrastructure.db import Database

    async def _runner() -> Any:
        db = Database(app.state.settings.database_url)
        try:
            async with db.session() as session:
                return await fn(session)
        finally:
            await db.dispose()

    return asyncio.run(_runner())
