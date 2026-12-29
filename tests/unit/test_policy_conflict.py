"""Unit tests for the policy engine and order conflict detection."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from gogo_travel.application.conflict import detect_conflicts, next_day, transit_hours
from gogo_travel.application.policy import PolicyService, city_tier, parse_level
from gogo_travel.domain.enums import OrderStatus, Severity
from gogo_travel.domain.models import PolicyRule, TravelOrder, UserProfile
from gogo_travel.infrastructure.db import Database
from gogo_travel.infrastructure.repositories import PolicyRepository


def test_city_tier_and_level_parsing() -> None:
    assert city_tier("北京") == "一线"
    assert city_tier("成都") == "新一线"
    assert city_tier("拉萨") == "其他"
    assert parse_level("P7") == 7
    assert parse_level("p9") == 9
    assert parse_level("unknown") is None


def test_transit_hours() -> None:
    assert transit_hours("北京", "北京") == 0.0
    assert transit_hours("北京", "上海") == 4.5
    assert transit_hours("上海", "拉萨") == 3.0


async def test_policy_service_violations() -> None:
    db = Database("sqlite+aiosqlite:///:memory:")
    await db.create_all()
    async with db.session() as session:
        await PolicyRepository(session).add_rule(
            PolicyRule(
                level_min=7,
                level_max=8,
                city_tier="一线",
                flight_class="公务舱",
                train_seat_class="一等座",
                hotel_limit=900,
                daily_meal_limit=150,
                daily_transport_limit=100,
                approval_threshold=5000,
                advance_booking_days=3,
            )
        )
        service = PolicyService(session)
        profile = UserProfile(user_id="u_001", level="P7")

        ok_result = await service.check(
            profile=profile,
            departure_city="北京",
            destination="上海",
            departure_date=(date.today() + timedelta(days=10)).isoformat(),
            flight_class="公务舱",
            hotel_price=850,
            estimated_total=3000,
        )
        assert ok_result.allowed is True
        assert ok_result.violations == []
        assert ok_result.city_tier == "一线"

        bad = await service.check(
            profile=profile,
            departure_city="北京",
            destination="上海",
            departure_date=(date.today() + timedelta(days=1)).isoformat(),
            flight_class="头等舱",
            hotel_price=1200,
            estimated_total=6800,
        )
        assert bad.allowed is False
        rules = {v.rule: v for v in bad.violations}
        assert rules["hotel_limit"].severity == Severity.HIGH
        assert rules["flight_class"].severity == Severity.HIGH
        assert rules["advance_booking_days"].severity == Severity.MEDIUM
        assert rules["approval_threshold"].severity == Severity.LOW

        no_rule = await service.check(
            profile=UserProfile(user_id="u_x", level="P1"),
            destination="上海",
            departure_city="北京",
            departure_date=None,
        )
        assert no_rule.rule is None and no_rule.allowed is True
    await db.dispose()


def _order(order_id: str, dep: str, ret: str, *, from_city: str = "北京", to_city: str = "上海") -> TravelOrder:
    return TravelOrder(
        order_id=order_id,
        user_id="u_001",
        departure_city=from_city,
        destination=to_city,
        departure_date=dep,
        return_date=ret,
        status=OrderStatus.SUBMITTED,
    )


def test_conflict_same_city_overlap() -> None:
    existing = [_order("o1", "2027-01-10", "2027-01-12")]
    new = _order("o2", "2027-01-11", "2027-01-13")
    conflicts = detect_conflicts(new, existing)
    assert any(c.conflict_type == "same_city_overlap" and c.severity == Severity.HIGH for c in conflicts)
    assert all(c.related_order_id == "o1" for c in conflicts)


def test_conflict_cross_city_transit_insufficient() -> None:
    existing = [_order("o1", "2027-01-10", "2027-01-12", from_city="北京", to_city="广州")]
    # returning from 广州 at 18:00 on 01-12, departing 北京 at 09:00 on 01-13 (gap 15h) is fine
    assert not any(
        c.conflict_type == "transit_insufficient"
        for c in detect_conflicts(_order("o2", "2027-01-13", "2027-01-14", from_city="北京", to_city="上海"), existing)
    )
    # same-day cross-city: returning 18:00 and departing 09:00 same day -> impossible
    same_day = _order("o3", "2027-01-12", "2027-01-14", from_city="北京", to_city="上海")
    conflicts = detect_conflicts(same_day, existing)
    assert any(c.conflict_type == "transit_insufficient" and c.severity == Severity.HIGH for c in conflicts)


def test_conflict_no_overlap_for_distant_orders() -> None:
    existing = [_order("o1", "2027-01-10", "2027-01-12")]
    assert detect_conflicts(_order("o2", "2027-02-01", "2027-02-03"), existing) == []
    assert next_day("2027-01-31") == "2027-02-01"
    assert _order("x", "bad-date", "bad-date").order_id == "x"


@pytest.mark.parametrize("gap_days", [1, 5])
def test_conflict_transit_boundary(gap_days: int) -> None:
    existing = [_order("o1", "2027-03-01", "2027-03-03", from_city="北京", to_city="成都")]
    new = _order("o2", f"2027-03-{3 + gap_days:02d}", "2027-03-10", from_city="成都", to_city="上海")
    conflicts = detect_conflicts(new, existing)
    # next day 09:00 departure leaves 15h > 3h default transit, so feasible
    assert not any(c.conflict_type == "transit_insufficient" for c in conflicts)
