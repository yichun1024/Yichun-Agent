"""Repository tests on an in-memory SQLite database."""

from __future__ import annotations

from datetime import date, datetime

import pytest

from gogo_travel.domain.enums import (
    ApprovalStatus,
    BookingStatus,
    BookingType,
    OrderStatus,
    Role,
)
from gogo_travel.domain.models import (
    ApprovalRecord,
    BookingRecord,
    PolicyRule,
    TravelOrder,
    UserProfile,
)
from gogo_travel.infrastructure.chat_repositories import (
    AuditRepository,
    ConversationRepository,
    KnowledgeRepository,
    MessageRepository,
    PreferenceRepository,
    SessionRepository,
    new_id,
)
from gogo_travel.infrastructure.db import Database
from gogo_travel.infrastructure.repositories import (
    ApiKeyRepository,
    ApprovalRepository,
    BookingRepository,
    OrderRepository,
    PolicyRepository,
    UserRepository,
)


@pytest.fixture
async def db():
    database = Database("sqlite+aiosqlite:///:memory:")
    await database.create_all()
    yield database
    await database.dispose()


async def test_user_and_profile_repository(db: Database) -> None:
    async with db.session() as session:
        repo = UserRepository(session)
        account = await repo.create_account(user_id="u_001", username="alice", password_hash="h", role=Role.ADMIN)
        assert account.role == Role.ADMIN
        loaded = await repo.get_account_by_username("alice")
        assert loaded is not None and loaded.user_id == "u_001"
        await repo.upsert_profile(UserProfile(user_id="u_001", base_city="北京", level="P7", phone="13800000001"))
        profile = await repo.get_profile("u_001")
        assert profile is not None and profile.base_city == "北京"
        await repo.upsert_profile(UserProfile(user_id="u_001", base_city="上海", level="P7"))
        assert (await repo.get_profile("u_001")).base_city == "上海"  # type: ignore[union-attr]


async def test_order_and_active_list(db: Database) -> None:
    async with db.session() as session:
        repo = OrderRepository(session)
        await repo.add(
            TravelOrder(
                order_id="o1", user_id="u1", destination="上海", departure_city="北京", status=OrderStatus.DRAFT
            )
        )
        await repo.add(TravelOrder(order_id="o2", user_id="u1", destination="深圳", status=OrderStatus.SUBMITTED))
        orders, total = await repo.list_by_user("u1")
        assert total == 2 and len(orders) == 2
        updated = await repo.update("o1", status=OrderStatus.SUBMITTED)
        assert updated is not None and updated.status == OrderStatus.SUBMITTED
        active = await repo.list_active_by_user("u1")
        assert {o.order_id for o in active} == {"o1", "o2"}
        draft_only, count = await repo.list_by_user("u1", status=OrderStatus.DRAFT)
        assert count == 0 and draft_only == []


async def test_policy_rule_lookup(db: Database) -> None:
    async with db.session() as session:
        repo = PolicyRepository(session)
        await repo.add_rule(
            PolicyRule(
                level_min=5,
                level_max=6,
                city_tier="一线",
                flight_class="经济舱",
                hotel_limit=600,
                daily_meal_limit=100,
            )
        )
        await repo.add_rule(
            PolicyRule(level_min=7, level_max=99, city_tier="一线", flight_class="公务舱", hotel_limit=900)
        )
        rule = await repo.get_rule(6, "一线")
        assert rule is not None and rule.hotel_limit == 600
        assert (await repo.get_rule(7, "一线")).flight_class == "公务舱"  # type: ignore[union-attr]
        assert await repo.get_rule(6, "其他") is None
        assert await repo.count() == 2


async def test_approval_and_booking_repository(db: Database) -> None:
    async with db.session() as session:
        approvals = ApprovalRepository(session)
        await approvals.add(
            ApprovalRecord(
                process_instance_id="ap1", user_id="u1", title="出差申请", order_id="o1", status=ApprovalStatus.PENDING
            )
        )
        pending, total = await approvals.list_records(status=ApprovalStatus.PENDING)
        assert total == 1 and pending[0].process_instance_id == "ap1"
        decided = await approvals.update_status("ap1", ApprovalStatus.APPROVED, remark="同意")
        assert decided is not None and decided.status == ApprovalStatus.APPROVED

        bookings = BookingRepository(session)
        await bookings.add(
            BookingRecord(
                booking_id="b1",
                user_id="u1",
                biz_type=BookingType.FLIGHT,
                platform="tuniu",
                external_order_no="TN001",
                status=BookingStatus.CONFIRMED,
                title="北京→上海",
                total_amount=1280.0,
            )
        )
        found = await bookings.find_by_external("tuniu", "FLIGHT", "TN001")
        assert found is not None and found.booking_id == "b1"
        items, count = await bookings.list_by_user("u1", biz_type="FLIGHT")
        assert count == 1 and items[0].status == BookingStatus.CONFIRMED
        cancelled = await bookings.update_status("b1", BookingStatus.CANCELLED)
        assert cancelled is not None and cancelled.status == BookingStatus.CANCELLED
        assert await bookings.list_by_user("other_user") == ([], 0)


async def test_api_key_repository(db: Database) -> None:
    async with db.session() as session:
        repo = ApiKeyRepository(session)
        await repo.upsert("u1", "tuniu", "enc-1")
        await repo.upsert("u1", "tuniu", "enc-2")
        assert await repo.get("u1", "tuniu") == "enc-2"
        assert await repo.get("u1", "other") is None


async def test_chat_conversation_and_message_repository(db: Database) -> None:
    async with db.session() as session:
        conversations = ConversationRepository(session)
        await conversations.ensure("c1", "u1", title="周末上海出差")
        items, total = await conversations.list_by_user("u1")
        assert total == 1 and items[0]["conversation_id"] == "c1"
        assert await conversations.rename("c1", "u1", "新标题") is True
        assert await conversations.get("c1", "other") is None

        messages = MessageRepository(session)
        mid = await messages.add(conversation_id="c1", role="user", content="帮我订机票")
        agent_mid = await messages.add(
            conversation_id="c1", role="agent", content="好的", agent_name="master", extra={"progress": []}
        )
        assert mid != agent_mid
        listed = await messages.list_by_conversation("c1")
        assert [m["role"] for m in listed] == ["user", "agent"]
        assert await messages.set_feedback(agent_mid, "LIKE") is True
        assert (await messages.list_by_conversation("c1"))[1]["feedback"] == "LIKE"
        assert await conversations.soft_delete("c1", "u1") is True
        assert await conversations.get("c1") is None


async def test_session_knowledge_audit_preference(db: Database) -> None:
    async with db.session() as session:
        sessions = SessionRepository(session)
        await sessions.save("s1", "state", {"messages": [{"role": "user", "content": "hi"}]})
        loaded = await sessions.load("s1")
        assert loaded is not None and loaded["messages"][0]["content"] == "hi"
        await sessions.save("s1", "state", {"messages": []})
        assert (await sessions.load("s1"))["messages"] == []  # type: ignore[index]

        knowledge = KnowledgeRepository(session)
        await knowledge.add_chunk(
            kb_name="attractions",
            chunk_id="att_1",
            content="外滩是上海地标",
            content_hash="h1",
            embedding=[0.1, 0.2],
            meta={"source": "xlsx"},
        )
        await knowledge.add_chunk(
            kb_name="attractions", chunk_id="att_1", content="duplicate", content_hash="h1", embedding=None
        )
        assert await knowledge.count("attractions") == 1

        audits = AuditRepository(session)
        await audits.add(action="login", user_id="u1", detail={"ok": True}, request_id="r1")
        assert len(await audits.list_recent()) == 1

        prefs = PreferenceRepository(session)
        await prefs.set("u1", {"seat": "靠窗", "hotel": "全季"})
        await prefs.set("u1", {"seat": "过道"})
        assert await prefs.get_all("u1") == {"seat": "过道", "hotel": "全季"}


async def test_new_id_and_dates() -> None:
    assert new_id("x_").startswith("x_")
    assert len(new_id()) == 16
    assert date(2026, 12, 29) < date(2027, 1, 1)
    assert isinstance(datetime.utcnow(), datetime)
