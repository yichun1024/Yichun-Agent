"""Tests for admin endpoints: audit log query, runtime status and knowledge search."""

from __future__ import annotations

from tests.conftest import login


def test_admin_endpoints_require_admin(client) -> None:
    assert client.get("/api/admin/runtime").status_code == 401
    assert client.get("/api/admin/audit-logs").status_code == 401
    assert client.get("/api/admin/knowledge/search?q=wai").status_code == 401
    user_headers = login(client)
    assert client.get("/api/admin/runtime", headers=user_headers).status_code == 403
    assert client.get("/api/admin/audit-logs", headers=user_headers).status_code == 403
    assert client.get("/api/admin/knowledge/search", params={"q": "外滩"}, headers=user_headers).status_code == 403


def test_admin_audit_logs_filter_and_pagination(client) -> None:
    user_headers = login(client)
    admin_headers = login(client, "admin", "admin123")

    created = client.post(
        "/api/orders",
        headers=user_headers,
        json={
            "destination": "上海",
            "departure_city": "北京",
            "departure_date": "2027-01-10",
            "return_date": "2027-01-12",
            "purpose": "客户拜访",
        },
    )
    assert created.status_code == 200, created.text

    all_logs = client.get("/api/admin/audit-logs", params={"page_size": 50}, headers=admin_headers).json()["data"]
    assert all_logs["total"] >= 3
    actions = {item["action"] for item in all_logs["items"]}
    assert {"auth.login", "order.create"} <= actions

    orders_only = client.get("/api/admin/audit-logs", params={"action": "order.create"}, headers=admin_headers).json()[
        "data"
    ]
    assert orders_only["total"] == 1
    entry = orders_only["items"][0]
    assert entry["user_id"] == "u_001"
    assert entry["resource"]
    assert entry["request_id"]

    alice_logins = client.get(
        "/api/admin/audit-logs", params={"action": "auth.login", "user_id": "u_001"}, headers=admin_headers
    ).json()["data"]
    assert alice_logins["total"] == 1

    nothing = client.get("/api/admin/audit-logs", params={"action": "no.such.action"}, headers=admin_headers).json()[
        "data"
    ]
    assert nothing["total"] == 0 and nothing["items"] == []

    first_page = client.get(
        "/api/admin/audit-logs", params={"page_num": 1, "page_size": 2}, headers=admin_headers
    ).json()["data"]
    second_page = client.get(
        "/api/admin/audit-logs", params={"page_num": 2, "page_size": 2}, headers=admin_headers
    ).json()["data"]
    assert len(first_page["items"]) == 2 and first_page["total"] == 3
    assert len(second_page["items"]) == 1
    assert second_page["items"][0]["id"] < first_page["items"][0]["id"]


def test_admin_runtime_status(client) -> None:
    admin_headers = login(client, "admin", "admin123")
    resp = client.get("/api/admin/runtime", headers=admin_headers)
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["version"]
    assert data["environment"] == "test"
    names = {agent["name"] for agent in data["agents"]}
    assert {"master", "info", "itinerary_plan", "booking", "reimbursement"} <= names
    runtime = data["runtime"]
    assert runtime["max_iterations"] == 6
    assert runtime["running_executions"] == 0
    assert runtime["circuit_breakers"] == {}
    assert runtime["tool_circuit_breaker_enabled"] is False
    assert runtime["rate_limit_enabled"] is True
    assert runtime["longterm_memory_enabled"] is True
    assert data["knowledge"].get("attractions", 0) > 0
    assert data["cache_backend"] == "memory"
    assert data["llm"] == {"configured": False, "model": "qwen-plus", "fast_model": "qwen-turbo"}
    assert data["integrations"]["storage_backend"] == "local"


def test_admin_knowledge_search(client) -> None:
    admin_headers = login(client, "admin", "admin123")
    resp = client.get(
        "/api/admin/knowledge/search",
        params={"q": "外滩", "kb": "attractions", "top_k": 3},
        headers=admin_headers,
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["kb"] == "attractions"
    assert data["available"] == ["attractions", "corporate_travel_policy", "corporate_travel_guidelines"]
    assert data["results"]
    assert any("外滩" in item["content"] for item in data["results"])
    assert all(0 <= item["score"] <= 1 for item in data["results"])

    bad_kb = client.get("/api/admin/knowledge/search", params={"q": "外滩", "kb": "nope"}, headers=admin_headers)
    assert bad_kb.status_code == 400

    missing_q = client.get("/api/admin/knowledge/search", headers=admin_headers)
    assert missing_q.status_code == 422

    too_many = client.get("/api/admin/knowledge/search", params={"q": "外滩", "top_k": 99}, headers=admin_headers)
    assert too_many.status_code == 422
