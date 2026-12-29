"""Tests for Prometheus metrics middleware and endpoint."""

from __future__ import annotations

from fastapi.testclient import TestClient

from gogo_travel.core.settings import Settings
from gogo_travel.main import create_app
from gogo_travel.observability.metrics import inc_llm_tokens


def test_metrics_endpoint_records_http_requests(tmp_path) -> None:
    settings = Settings(
        _env_file=None,
        environment="test",
        database_url=f"sqlite+aiosqlite:///{tmp_path.as_posix()}/metrics.db",
        data_dir=str(tmp_path / "data"),
        metrics_enabled=True,
    )
    app = create_app(settings)
    with TestClient(app) as client:
        assert client.get("/health/live").status_code == 200
        inc_llm_tokens(12, 8, "qwen-plus")
        resp = client.get("/metrics")
        assert resp.status_code == 200
        body = resp.text
        assert "gogo_http_requests_total" in body
        assert 'path="/health/live"' in body
        assert "gogo_llm_tokens_total" in body
        assert 'model="qwen-plus"' in body


def test_metrics_can_be_disabled(tmp_path) -> None:
    settings = Settings(
        _env_file=None,
        environment="test",
        database_url=f"sqlite+aiosqlite:///{tmp_path.as_posix()}/metrics2.db",
        data_dir=str(tmp_path / "data"),
        metrics_enabled=False,
    )
    app = create_app(settings)
    with TestClient(app) as client:
        assert client.get("/health/live").status_code == 200
