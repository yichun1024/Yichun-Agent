"""Deterministic round-trip itinerary planner: candidate combination, scoring and 4 archetypes."""

from __future__ import annotations

from datetime import date
from typing import Any

from gogo_travel.agent.runtime.toolkit import ToolContext, Toolkit
from gogo_travel.domain.models import ItineraryOption, PlanCandidate


def _nights(departure: date, return_date: date) -> int:
    return max(0, (return_date - departure).days)


def _duration(candidate: PlanCandidate | None) -> int:
    if candidate is None:
        return 0
    if candidate.duration_minutes is not None:
        return candidate.duration_minutes
    if candidate.depart_time and candidate.arrive_time:
        return int((candidate.arrive_time - candidate.depart_time).total_seconds() // 60)
    return 0


def _preference_score(option: ItineraryOption, preferences: dict[str, Any] | None) -> float:
    if not preferences:
        return 0.5
    score = 0.5
    checks = 0
    if option.hotel is not None:
        brand = preferences.get("hotel_brand")
        if brand and brand != "不限":
            checks += 1
            attrs = option.hotel.attributes
            haystack = " ".join(str(attrs.get(k, "")) for k in ("brand", "name", "title"))
            if str(brand) in haystack:
                score += 0.5
        level = preferences.get("hotel_level")
        if level and level != "不限":
            checks += 1
            if str(option.hotel.attributes.get("level", "")) == str(level):
                score += 0.3
    if option.outbound is not None:
        seat = preferences.get("seat")
        if seat and seat != "不限":
            checks += 1
            if str(option.outbound.attributes.get("seat", "")) == str(seat):
                score += 0.2
    return min(1.0, score) if checks else 0.5


def plan_round_trip(
    *,
    outbound: list[PlanCandidate],
    hotels: list[PlanCandidate],
    inbound: list[PlanCandidate],
    nights: int,
    budget_total: float | None = None,
    preferences: dict[str, Any] | None = None,
) -> list[ItineraryOption]:
    combos: list[ItineraryOption] = []
    hotels_list = hotels or []
    for out in outbound:
        for hotel in hotels_list:
            for back in inbound:
                total = round(
                    out.price + (hotel.price * max(nights, 1) if hotel.price else 0.0) + back.price,
                    2,
                )
                option = ItineraryOption(
                    label="",
                    outbound=out,
                    hotel=hotel,
                    inbound=back,
                    total_price=total,
                    policy_pass=budget_total is None or total <= budget_total,
                )
                option.reasons.append(f"总价 ¥{total:.0f}")
                combos.append(option)
    if not combos:
        return []

    max_price = max(c.total_price for c in combos) or 1.0
    durations = [_duration(c.outbound) + _duration(c.inbound) for c in combos]
    max_duration = max(durations) or 1

    for option, duration in zip(combos, durations, strict=True):
        price_score = 1.0 - (option.total_price / max_price)
        time_score = 1.0 - (duration / max_duration)
        pref_score = _preference_score(option, preferences)
        option.score = round(0.5 * price_score + 0.3 * time_score + 0.2 * pref_score, 4)

    picked: list[ItineraryOption] = []
    used: set[int] = set()

    def _take(candidate: ItineraryOption, label: str, reason: str) -> None:
        key = id(candidate)
        if key in used:
            return
        used.add(key)
        candidate.label = label
        candidate.reasons.append(reason)
        picked.append(candidate)

    # 1) 经济: lowest total price
    cheapest = min(combos, key=lambda c: c.total_price)
    _take(cheapest, "经济", "总价最低")

    # 2) 舒适: highest hotel rating/star among combos, then price
    def _hotel_comfort(c: ItineraryOption) -> tuple[float, float]:
        rating = float((c.hotel.attributes if c.hotel else {}).get("rating", 0) or 0)
        star = float((c.hotel.attributes if c.hotel else {}).get("star", 0) or 0)
        return (rating + star, -c.total_price)

    _take(max(combos, key=_hotel_comfort), "舒适", "酒店品质最好")

    # 3) 时效: shortest total travel duration
    fastest = min(zip(combos, durations, strict=True), key=lambda pair: (pair[1], pair[0].total_price))[0]
    _take(fastest, "时效", "在途耗时最短")

    # 4) 均衡: best composite score among remaining combos (prefer policy-passing options)
    remaining = [c for c in combos if id(c) not in used]
    if remaining:
        balanced = max(remaining, key=lambda c: (c.policy_pass, c.score, -c.total_price))
        _take(balanced, "均衡", "综合性价比最高")

    # 5) 政策合规优先（若预算内没有均衡项且存在其它合规项）
    if budget_total is not None and not any(o.policy_pass for o in picked):
        passing = [c for c in combos if c.policy_pass]
        if passing:
            best_pass = max(passing, key=lambda c: c.score)
            _take(best_pass, "合规优先", "预算内综合评分最高")

    order = {"经济": 0, "舒适": 1, "时效": 2, "均衡": 3, "合规优先": 4}
    picked.sort(key=lambda c: order.get(c.label, 9))
    return picked


def register_planner_tools(toolkit: Toolkit) -> None:
    async def plan_itinerary(
        ctx: ToolContext,
        origin: str,
        destination: str,
        departure_date: str,
        return_date: str,
        outbound: list[dict[str, Any]] | None = None,
        hotels: list[dict[str, Any]] | None = None,
        inbound: list[dict[str, Any]] | None = None,
        budget_total: float | None = None,
    ) -> dict[str, Any]:
        try:
            nights = _nights(date.fromisoformat(departure_date[:10]), date.fromisoformat(return_date[:10]))
        except ValueError:
            return {"error": "日期格式应为 YYYY-MM-DD"}
        preferences = {}
        if ctx is not None:
            preferences = ctx.state.get("preferences", {}) if isinstance(ctx.state, dict) else {}
        options = plan_round_trip(
            outbound=[PlanCandidate.model_validate(c) for c in (outbound or [])],
            hotels=[PlanCandidate.model_validate(c) for c in (hotels or [])],
            inbound=[PlanCandidate.model_validate(c) for c in (inbound or [])],
            nights=nights,
            budget_total=budget_total,
            preferences=preferences,
        )
        if not options:
            return {"error": "没有可用候选，请先提供去程/酒店/返程候选"}
        return {
            "origin": origin,
            "destination": destination,
            "nights": nights,
            "budget_total": budget_total,
            "options": [o.model_dump(mode="json") for o in options],
            "recommended": max(options, key=lambda o: (o.policy_pass, o.score)).label,
        }

    toolkit.add(
        "plan_itinerary",
        "根据去程、酒店、返程候选计算往返方案，返回 经济/舒适/时效/均衡 四类代表方案",
        plan_itinerary,
        properties={
            "origin": {"type": "string"},
            "destination": {"type": "string"},
            "departure_date": {"type": "string"},
            "return_date": {"type": "string"},
            "outbound": {"type": "array", "items": {"type": "object"}},
            "hotels": {"type": "array", "items": {"type": "object"}},
            "inbound": {"type": "array", "items": {"type": "object"}},
            "budget_total": {"type": "number"},
        },
        required=["origin", "destination", "departure_date", "return_date"],
        group="planner",
    )
