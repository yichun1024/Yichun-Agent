"""Database layer tests (SQLite in-memory)."""

from __future__ import annotations

from sqlalchemy import select

from gogo_travel.infrastructure.db import Database
from gogo_travel.infrastructure.tables import Base, TravelOrderTable, UserAccountTable


def test_expected_tables_registered() -> None:
    names = set(Base.metadata.tables.keys())
    assert {
        "user_account",
        "user_profile",
        "travel_order",
        "approval_record",
        "travel_policy_rule",
        "chat_conversation",
        "chat_message",
        "user_api_key",
        "booking_record",
        "agentscope_session",
        "user_preference",
        "knowledge_chunk",
        "audit_log",
    } <= names


async def test_database_create_crud_and_drop() -> None:
    db = Database("sqlite+aiosqlite:///:memory:")
    await db.create_all()
    async with db.session() as session:
        session.add(UserAccountTable(user_id="u_001", username="alice", password="hash", role="ADMIN"))
        session.add(TravelOrderTable(order_id="o1", user_id="u_001", destination="上海"))

    async with db.session() as session:
        account = (
            await session.execute(select(UserAccountTable).where(UserAccountTable.username == "alice"))
        ).scalar_one()
        assert account.role == "ADMIN"
        order = await session.get(TravelOrderTable, "o1")
        assert order is not None
        assert order.status == "DRAFT"

    await db.drop_all()
    await db.dispose()
