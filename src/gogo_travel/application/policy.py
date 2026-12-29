"""Travel policy rule engine: level x city tier limits, advance booking and approval thresholds."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import yaml
from sqlalchemy.ext.asyncio import AsyncSession

from gogo_travel.domain.enums import Severity
from gogo_travel.domain.models import PolicyCheckResult, PolicyRule, PolicyViolation, UserProfile
from gogo_travel.infrastructure.repositories import PolicyRepository

CITY_TIER_PATH = Path("resources/city-tier.yml")

CABIN_RANK = {"经济舱": 1, "超级经济舱": 2, "公务舱": 3, "头等舱": 4}
SEAT_RANK = {"二等座": 1, "一等座": 2, "商务座": 3}


def load_city_tiers(path: Path | None = None) -> dict[str, str]:
    tiers = {"一线", "新一线"}
    mapping: dict[str, str] = {}
    target = path or CITY_TIER_PATH
    if not target.exists():
        return mapping
    data = yaml.safe_load(target.read_text(encoding="utf-8")) or {}
    default = data.get("default", "其他")
    for tier in tiers:
        for city in data.get(tier, []) or []:
            mapping[str(city)] = tier
    return mapping if default else mapping


def city_tier(city: str | None) -> str:
    if not city:
        return "其他"
    mapping = load_city_tiers()
    name = city.strip()
    return mapping.get(name, "其他")


def parse_level(level: str | None) -> int | None:
    if not level:
        return None
    text = level.strip().upper().lstrip("P")
    try:
        return int(text)
    except ValueError:
        return None


def _days_until(departure: str | None) -> int | None:
    if not departure:
        return None
    try:
        target = date.fromisoformat(departure[:10])
    except ValueError:
        return None
    return (target - date.today()).days


class PolicyService:
    def __init__(self, session: AsyncSession) -> None:
        self.repo = PolicyRepository(session)

    async def get_rule(self, level: str | None, city: str | None) -> PolicyRule | None:
        parsed = parse_level(level)
        if parsed is None:
            return None
        return await self.repo.get_rule(parsed, city_tier(city))

    async def check(
        self,
        *,
        profile: UserProfile,
        departure_city: str | None,
        destination: str | None,
        departure_date: str | None,
        flight_class: str | None = None,
        train_seat_class: str | None = None,
        hotel_price: float | None = None,
        estimated_total: float | None = None,
    ) -> PolicyCheckResult:
        tier = city_tier(destination or departure_city)
        rule = await self.get_rule(profile.level, destination or departure_city)
        if rule is None:
            return PolicyCheckResult(allowed=True, level=profile.level, city=destination, city_tier=tier, rule=None)

        violations: list[PolicyViolation] = []
        if flight_class and rule.flight_class:
            if CABIN_RANK.get(flight_class, 0) > CABIN_RANK.get(rule.flight_class, 99):
                violations.append(
                    PolicyViolation(
                        rule="flight_class",
                        message=f"{profile.level} 职级在{tier}城市仅允许 {rule.flight_class}",
                        severity=Severity.HIGH,
                        actual=flight_class,
                        limit=rule.flight_class,
                    )
                )
        if train_seat_class and rule.train_seat_class:
            if SEAT_RANK.get(train_seat_class, 0) > SEAT_RANK.get(rule.train_seat_class, 99):
                violations.append(
                    PolicyViolation(
                        rule="train_seat_class",
                        message=f"{profile.level} 职级在{tier}城市仅允许 {rule.train_seat_class}",
                        severity=Severity.MEDIUM,
                        actual=train_seat_class,
                        limit=rule.train_seat_class,
                    )
                )
        if hotel_price is not None and hotel_price > rule.hotel_limit:
            violations.append(
                PolicyViolation(
                    rule="hotel_limit",
                    message=f"酒店价格 {hotel_price} 超过上限 {rule.hotel_limit} 元/晚",
                    severity=Severity.HIGH,
                    actual=hotel_price,
                    limit=rule.hotel_limit,
                )
            )
        days = _days_until(departure_date)
        if days is not None and days < rule.advance_booking_days:
            violations.append(
                PolicyViolation(
                    rule="advance_booking_days",
                    message=f"距出发仅 {max(days, 0)} 天，少于提前预订要求 {rule.advance_booking_days} 天",
                    severity=Severity.MEDIUM,
                    actual=days,
                    limit=rule.advance_booking_days,
                )
            )
        if estimated_total is not None and rule.approval_threshold and estimated_total > rule.approval_threshold:
            violations.append(
                PolicyViolation(
                    rule="approval_threshold",
                    message=f"预计费用 {estimated_total} 元超过审批阈值 {rule.approval_threshold} 元，需提交审批",
                    severity=Severity.LOW,
                    actual=estimated_total,
                    limit=rule.approval_threshold,
                )
            )
        allowed = not any(v.severity == Severity.HIGH for v in violations)
        return PolicyCheckResult(
            allowed=allowed, level=profile.level, city=destination, city_tier=tier, violations=violations, rule=rule
        )
