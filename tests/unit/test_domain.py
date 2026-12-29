"""Unit tests for domain models and enums."""

from __future__ import annotations

from gogo_travel.domain.enums import AgentName, BookingType, IntentCategory, OrderStatus, Role, Severity
from gogo_travel.domain.models import (
    IntentItem,
    IntentResult,
    OrderConflict,
    PolicyRule,
    ReviewCheck,
    ReviewReport,
)


def test_domain_enums_are_stable() -> None:
    assert Role.ADMIN == "ADMIN"
    assert OrderStatus.CANCELLED == "CANCELLED"
    assert BookingType.HOTEL == "HOTEL"
    assert IntentCategory.ITINERARY_PLAN == "itinerary_plan"
    assert AgentName.INFO == "info"
    assert Severity.HIGH == "HIGH"


def test_intent_result_primary() -> None:
    result = IntentResult(
        query="帮我订机票",
        intents=[IntentItem(intent=IntentCategory.BOOKING, target_agent=AgentName.BOOKING, confidence="high")],
    )
    assert result.primary is not None
    assert result.primary.target_agent == AgentName.BOOKING
    assert result.multi_intent is False


def test_policy_rule_defaults() -> None:
    rule = PolicyRule(level_min=5, level_max=6, city_tier="一线")
    assert rule.hotel_limit == 0
    assert rule.hotel_star_limit == 4
    assert rule.advance_booking_days == 3


def test_review_report_failed_checks() -> None:
    report = ReviewReport(
        checks=[
            ReviewCheck(dimension="timing", passed=True, score=90, message="ok"),
            ReviewCheck(dimension="budget", passed=False, score=40, message="超预算"),
        ],
        passed=False,
    )
    assert len(report.failed_checks) == 1
    assert report.failed_checks[0].dimension == "budget"


def test_conflict_model() -> None:
    conflict = OrderConflict(severity=Severity.HIGH, conflict_type="time_overlap", message="时间重叠")
    assert conflict.related_order_id is None
