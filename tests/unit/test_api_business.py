"""API tests for auth, orders, approvals, bookings, preferences and conversations."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import select

from gogo_travel.infrastructure.chat_repositories import (
    ConversationRepository,
    MessageRepository,
    new_id,
)
from gogo_travel.infrastructure.tables import BookingRecordTable, UserAccountTable
from tests.conftest import login, run_db


def test_login_failure_and_success(client) -> None:
    bad = client.post("/api/auth/login", json={"username": "alice", "password": "wrong"})
    assert bad.status_code == 401
    assert bad.json()["code"] == 40100

    headers = login(client)
    info = client.get("/api/auth/info", headers=headers)
    assert info.status_code == 200
    data = info.json()["data"]
    assert data["username"] == "alice"
    assert data["role"] == "USER"
    assert data["profile"]["level"] == "P7"


def test_unauthenticated_and_logout_revocation(client) -> None:
    assert client.get("/api/orders").status_code == 401
    headers = login(client)
    assert client.post("/api/auth/logout", headers=headers).status_code == 200
    assert client.get("/api/auth/info", headers=headers).status_code == 401


def test_order_lifecycle_with_approval(client, app) -> None:
    user_headers = login(client, "alice", "alice123")
    admin_headers = login(client, "admin", "admin123")

    created = client.post(
        "/api/orders",
        headers=user_headers,
        json={
            "departure_city": "北京",
            "destination": "上海",
            "departure_date": "2027-01-10",
            "return_date": "2027-01-12",
            "purpose": "客户拜访",
        },
    )
    assert created.status_code == 200, created.text
    order = created.json()["data"]["order"]
    assert order["status"] == "DRAFT"
    order_id = order["order_id"]

    # tenant isolation
    bob_headers = login(client, "bob", "bob123")
    assert client.get(f"/api/orders/{order_id}", headers=bob_headers).status_code == 403

    # only draft editable
    updated = client.patch(f"/api/orders/{order_id}", headers=user_headers, json={"purpose": "重点客户拜访"})
    assert updated.status_code == 200 and updated.json()["data"]["purpose"] == "重点客户拜访"

    submitted = client.post(f"/api/orders/{order_id}/submit", headers=user_headers)
    assert submitted.status_code == 200
    submitted_data = submitted.json()["data"]
    assert submitted_data["status"] == "SUBMITTED"
    approval_id = submitted_data["approval_id"]
    assert approval_id

    # cannot edit after submit
    assert client.patch(f"/api/orders/{order_id}", headers=user_headers, json={"purpose": "x"}).status_code == 409
    assert client.post(f"/api/orders/{order_id}/submit", headers=user_headers).status_code == 409

    # my approvals
    mine = client.get("/api/approvals", headers=user_headers)
    assert mine.status_code == 200 and len(mine.json()["data"]) == 1

    # admin queue
    assert client.get("/api/admin/approvals", headers=user_headers).status_code == 403
    queue = client.get("/api/admin/approvals", headers=admin_headers)
    assert queue.status_code == 200 and queue.json()["data"]["total"] == 1

    decided = client.post(
        f"/api/admin/approvals/{approval_id}/decision",
        headers=admin_headers,
        json={"decision": "APPROVED", "remark": "同意"},
    )
    assert decided.status_code == 200 and decided.json()["data"]["status"] == "APPROVED"
    # duplicate decision rejected
    again = client.post(
        f"/api/admin/approvals/{approval_id}/decision",
        headers=admin_headers,
        json={"decision": "REJECTED"},
    )
    assert again.status_code == 409

    detail = client.get(f"/api/orders/{order_id}", headers=user_headers)
    assert detail.json()["data"]["status"] == "APPROVED"

    # my-travel alias and cancel
    alias = client.get("/api/my-travel/orders", headers=user_headers)
    assert alias.status_code == 200 and alias.json()["data"]["total"] == 1
    cancelled = client.post(f"/api/orders/{order_id}/cancel", headers=user_headers)
    assert cancelled.status_code == 200 and cancelled.json()["data"]["status"] == "CANCELLED"
    assert client.post(f"/api/orders/{order_id}/cancel", headers=user_headers).status_code == 409


def test_order_conflict_detection_api(client) -> None:
    headers = login(client)
    first = client.post(
        "/api/orders",
        headers=headers,
        json={
            "departure_city": "北京",
            "destination": "上海",
            "departure_date": "2027-02-01",
            "return_date": "2027-02-03",
        },
    )
    assert first.status_code == 200
    first_id = first.json()["data"]["order"]["order_id"]
    assert client.post(f"/api/orders/{first_id}/submit", headers=headers).status_code == 200

    second = client.post(
        "/api/orders",
        headers=headers,
        json={
            "departure_city": "北京",
            "destination": "上海",
            "departure_date": "2027-02-02",
            "return_date": "2027-02-04",
        },
    )
    assert second.status_code == 200
    conflicts = second.json()["data"]["conflicts"]
    assert any(c["conflict_type"] == "same_city_overlap" and c["severity"] == "HIGH" for c in conflicts)


def test_approval_reject_and_dingtalk_callback_idempotent(client) -> None:
    user_headers = login(client)
    admin_headers = login(client, "admin", "admin123")
    order = client.post(
        "/api/orders",
        headers=user_headers,
        json={
            "departure_city": "北京",
            "destination": "深圳",
            "departure_date": "2027-03-01",
            "return_date": "2027-03-02",
        },
    ).json()["data"]["order"]
    submitted = client.post(f"/api/orders/{order['order_id']}/submit", headers=user_headers).json()["data"]
    approval_id = submitted["approval_id"]

    callback_body = {
        "event_id": "evt-1",
        "process_instance_id": approval_id,
        "decision": "APPROVED",
        "remark": "钉钉通过",
    }
    first = client.post("/api/callback/dingtalk/approval", json=callback_body)
    assert first.status_code == 200 and first.json()["data"]["duplicate"] is False
    second = client.post("/api/callback/dingtalk/approval", json=callback_body)
    assert second.json()["data"]["duplicate"] is True

    detail = client.get(f"/api/my-travel/orders/{order['order_id']}", headers=user_headers).json()["data"]
    assert detail["status"] == "APPROVED"
    assert client.get("/api/admin/approvals", headers=admin_headers).json()["data"]["total"] == 0


def test_preferences_and_booking_endpoints(client, app) -> None:
    headers = login(client)
    options = client.get("/api/preferences/options", headers=headers)
    assert options.status_code == 200 and "seat" in options.json()["data"]

    saved = client.post(
        "/api/preferences", headers=headers, json={"preferences": {"seat": "靠窗", "hotel_brand": "全季"}}
    )
    assert saved.status_code == 200
    loaded = client.get("/api/preferences", headers=headers)
    assert loaded.json()["data"]["preferences"] == {"seat": "靠窗", "hotel_brand": "全季"}

    async def _add_booking(session):
        session.add(
            BookingRecordTable(
                booking_id="BK_1",
                user_id="u_001",
                biz_type="FLIGHT",
                platform="tuniu",
                external_order_no="TN100",
                status="CONFIRMED",
                title="北京→上海 MU5101",
                total_amount=1280.0,
                booked_at=datetime.utcnow(),
            )
        )

    run_db(app, _add_booking)
    listed = client.get("/api/bookings", headers=headers)
    assert listed.status_code == 200 and listed.json()["data"]["total"] == 1
    cancelled = client.post("/api/bookings/BK_1/cancel", headers=headers)
    assert cancelled.status_code == 200 and cancelled.json()["data"]["status"] == "CANCELLED"
    assert client.post("/api/bookings/BK_1/cancel", headers=headers).status_code == 409


def test_conversation_endpoints(client, app) -> None:
    headers = login(client)
    login(client, "bob", "bob123")

    async def _seed(session):
        conv = ConversationRepository(session)
        await conv.ensure("sess-1", "u_001", title="周末上海出差")
        msgs = MessageRepository(session)
        await msgs.add(conversation_id="sess-1", role="user", content="帮我规划上海行程")
        await msgs.add(
            conversation_id="sess-1", role="agent", content="好的", agent_name="master", extra={"progress": []}
        )
        await conv.ensure("sess-bob", "u_002", title="bob session")

    run_db(app, _seed)
    listed = client.get("/api/chat/conversations", headers=headers)
    assert listed.status_code == 200
    assert listed.json()["data"]["total"] == 1
    messages = client.get("/api/chat/sess-1/messages", headers=headers)
    assert messages.status_code == 200 and len(messages.json()["data"]) == 2
    message_id = messages.json()["data"][1]["message_id"]
    fb = client.post(f"/api/chat/messages/{message_id}/feedback", headers=headers, json={"feedback": "LIKE"})
    assert fb.status_code == 200
    assert client.get("/api/chat/sess-bob/messages", headers=headers).status_code == 403
    assert client.patch("/api/chat/sess-1", headers=headers, json={"title": "新标题"}).status_code == 200
    assert client.delete("/api/chat/sess-1", headers=headers).status_code == 200
    assert (
        client.get("/api/chat/sess-1/messages", headers=headers).status_code == 200
    )  # soft deleted still readable by owner


def test_health_ready_and_seed_counts(client, app) -> None:
    ready = client.get("/health/ready")
    assert ready.status_code == 200 and ready.json()["data"]["checks"]["database"] == "ok"

    async def _counts(session):
        accounts = (await session.execute(select(UserAccountTable))).scalars().all()
        return {a.username for a in accounts}

    usernames = run_db(app, _counts)
    assert {"admin", "alice", "bob"} <= usernames
    assert new_id("T").startswith("T")
