"""Tests for application factory, response envelope, middleware and error handling."""

from __future__ import annotations

from fastapi.testclient import TestClient

from gogo_travel.core.errors import AppError
from gogo_travel.core.settings import Settings
from gogo_travel.main import create_app


def _client() -> TestClient:
    app = create_app(Settings(_env_file=None, environment="test"))

    @app.get("/_test/boom")
    async def boom() -> dict:
        raise AppError.bad_request("bad input", details={"field": "x"})

    @app.get("/_test/validate")
    async def validate(n: int) -> dict:
        return {"n": n}

    @app.get("/_test/crash")
    async def crash() -> dict:
        raise RuntimeError("kaboom")

    return TestClient(app, raise_server_exceptions=False)


def test_health_live_envelope_and_request_id() -> None:
    client = _client()
    resp = client.get("/health/live")
    assert resp.status_code == 200
    body = resp.json()
    assert body["code"] == 0
    assert body["data"]["status"] == "ok"
    assert body["request_id"] == resp.headers["x-request-id"]
    assert "nosniff" in resp.headers["x-content-type-options"]


def test_request_id_passthrough() -> None:
    client = _client()
    resp = client.get("/health/live", headers={"X-Request-Id": "trace-abc"})
    assert resp.headers["x-request-id"] == "trace-abc"
    assert resp.json()["request_id"] == "trace-abc"


def test_app_error_is_enveloped() -> None:
    client = _client()
    resp = client.get("/_test/boom")
    assert resp.status_code == 400
    body = resp.json()
    assert body["code"] == 40000
    assert body["message"] == "bad input"
    assert body["data"] == {"field": "x"}
    assert body["request_id"]


def test_validation_error_is_enveloped() -> None:
    client = _client()
    resp = client.get("/_test/validate", params={"n": "not-int"})
    assert resp.status_code == 422
    body = resp.json()
    assert body["code"] == 42200
    assert body["data"][0]["loc"]


def test_not_found_is_enveloped() -> None:
    client = _client()
    resp = client.get("/not-exist")
    assert resp.status_code == 404
    assert resp.json()["code"] == 40400


def test_unhandled_error_is_enveloped() -> None:
    client = _client()
    resp = client.get("/_test/crash")
    assert resp.status_code == 500
    assert resp.json()["code"] == 50000
    assert resp.json()["message"] == "服务内部错误"
