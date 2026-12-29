"""Six-dimension objective itinerary review engine: completeness, timing, O/D, budget, preference, route."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from gogo_travel.agent.runtime.toolkit import ToolContext, Toolkit
from gogo_travel.domain.enums import ReviewDimension, Severity
from gogo_travel.domain.models import ItineraryOption, ReviewCheck, ReviewReport


def _dt(value: str | datetime | None) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None


def _review_completeness(option: ItineraryOption, context: dict[str, Any]) -> ReviewCheck:
    issues: list[str] = []
    if not option.outbound:
        issues.append("缺少去程")
    if not option.hotel:
        issues.append("缺少酒店")
    if not option.inbound:
        issues.append("缺少返程")
    if context.get("departure_date") and context.get("return_date"):
        if str(context["return_date"]) < str(context["departure_date"]):
            issues.append("返回日期早于出发日期")
    passed = not issues
    return ReviewCheck(
        dimension=ReviewDimension.COMPLETENESS,
        passed=passed,
        score=100 if passed else max(0, 100 - 25 * len(issues)),
        message="行程要素完整" if passed else "；".join(issues),
        severity=Severity.HIGH if not passed else Severity.LOW,
    )


def _review_timing(option: ItineraryOption) -> ReviewCheck:
    problems: list[str] = []
    for label, cand in (("去程", option.outbound), ("返程", option.inbound)):
        if cand is None:
            continue
        dep, arr = _dt(cand.depart_time), _dt(cand.arrive_time)
        if dep and arr and arr < dep:
            problems.append(f"{label}到达时间早于出发时间")
    out_arr = _dt(option.outbound.arrive_time) if option.outbound else None
    back_dep = _dt(option.inbound.depart_time) if option.inbound else None
    if out_arr and back_dep and back_dep <= out_arr:
        problems.append("返程出发时间早于去程到达时间")
    passed = not problems
    return ReviewCheck(
        dimension=ReviewDimension.TIMING,
        passed=passed,
        score=100 if passed else 40,
        message="时间衔接合理" if passed else "；".join(problems),
        severity=Severity.HIGH if not passed else Severity.LOW,
    )


def _review_origin_destination(option: ItineraryOption, origin: str, destination: str) -> ReviewCheck:
    problems: list[str] = []
    if option.outbound is not None:
        frm = str(option.outbound.attributes.get("from", origin))
        to = str(option.outbound.attributes.get("to", destination))
        if origin and frm != origin:
            problems.append(f"去程出发地 {frm} 与设定 {origin} 不一致")
        if destination and to != destination:
            problems.append(f"去程目的地 {to} 与设定 {destination} 不一致")
    if option.inbound is not None:
        frm = str(option.inbound.attributes.get("from", destination))
        to = str(option.inbound.attributes.get("to", origin))
        if destination and frm != destination:
            problems.append(f"返程出发地 {frm} 与设定 {destination} 不一致")
        if origin and to != origin:
            problems.append(f"返程目的地 {to} 与设定 {origin} 不一致")
    passed = not problems
    return ReviewCheck(
        dimension=ReviewDimension.ORIGIN_DESTINATION,
        passed=passed,
        score=100 if passed else 50,
        message="出发/目的地匹配" if passed else "；".join(problems),
        severity=Severity.MEDIUM if not passed else Severity.LOW,
    )


def _review_budget(option: ItineraryOption, budget_total: float | None) -> ReviewCheck:
    if budget_total is None:
        return ReviewCheck(dimension=ReviewDimension.BUDGET, passed=True, score=100, message="未设置预算上限")
    if option.total_price <= budget_total:
        ratio = option.total_price / budget_total if budget_total else 0
        score = round(100 - max(0.0, ratio - 0.8) * 100, 1)
        return ReviewCheck(
            dimension=ReviewDimension.BUDGET,
            passed=True,
            score=min(100.0, score),
            message=f"总价 ¥{option.total_price:.0f} 在预算 ¥{budget_total:.0f} 内",
        )
    over = option.total_price - budget_total
    return ReviewCheck(
        dimension=ReviewDimension.BUDGET,
        passed=False,
        score=30,
        message=f"总价 ¥{option.total_price:.0f} 超出预算 ¥{budget_total:.0f}（超 ¥{over:.0f}）",
        severity=Severity.HIGH,
    )


def _review_preference(option: ItineraryOption, preferences: dict[str, Any] | None) -> ReviewCheck:
    if not preferences:
        return ReviewCheck(dimension=ReviewDimension.PREFERENCE, passed=True, score=80, message="未设置用户偏好")
    mismatches: list[str] = []
    matched = 0
    total = 0
    if option.hotel is not None:
        brand = preferences.get("hotel_brand")
        if brand and brand != "不限":
            total += 1
            attrs = option.hotel.attributes
            haystack = " ".join(str(attrs.get(k, "")) for k in ("brand", "name", "title"))
            if str(brand) in haystack:
                matched += 1
            else:
                mismatches.append(f"酒店品牌非 {brand}")
        level = preferences.get("hotel_level")
        if level and level != "不限":
            total += 1
            if str(option.hotel.attributes.get("level", "")) == str(level):
                matched += 1
            else:
                mismatches.append(f"酒店档次非 {level}")
    if option.outbound is not None:
        seat = preferences.get("seat")
        if seat and seat != "不限":
            total += 1
            if str(option.outbound.attributes.get("seat", "")) == str(seat):
                matched += 1
            else:
                mismatches.append(f"座位非 {seat}")
    if total == 0:
        return ReviewCheck(dimension=ReviewDimension.PREFERENCE, passed=True, score=85, message="无可比对的偏好项")
    passed = matched / total >= 0.5
    return ReviewCheck(
        dimension=ReviewDimension.PREFERENCE,
        passed=passed,
        score=round(100 * matched / total, 1),
        message="偏好基本满足" if passed else "偏好偏差：" + "；".join(mismatches),
        severity=Severity.LOW if passed else Severity.MEDIUM,
    )


def _travel_minutes(cand: Any) -> int:
    if cand is None:
        return 0
    if cand.duration_minutes is not None:
        return int(cand.duration_minutes)
    dep, arr = _dt(cand.depart_time), _dt(cand.arrive_time)
    if dep and arr:
        return int((arr - dep).total_seconds() // 60)
    return 0


def _review_route(option: ItineraryOption) -> ReviewCheck:
    total_minutes = _travel_minutes(option.outbound) + _travel_minutes(option.inbound)
    problems: list[str] = []
    if _travel_minutes(option.outbound) > 360:
        problems.append("去程在途时间超过 6 小时")
    if _travel_minutes(option.inbound) > 360:
        problems.append("返程在途时间超过 6 小时")
    passed = not problems
    score = 100.0 if passed else 55.0
    message = f"往返总在途 {total_minutes // 60} 小时 {total_minutes % 60} 分钟"
    if problems:
        message += "；" + "；".join(problems)
    return ReviewCheck(
        dimension=ReviewDimension.ROUTE,
        passed=passed,
        score=score,
        message=message,
        severity=Severity.LOW if passed else Severity.MEDIUM,
    )


def review_option(
    option: ItineraryOption,
    *,
    origin: str = "",
    destination: str = "",
    budget_total: float | None = None,
    preferences: dict[str, Any] | None = None,
    context: dict[str, Any] | None = None,
) -> ReviewReport:
    ctx = context or {}
    checks = [
        _review_completeness(option, ctx),
        _review_timing(option),
        _review_origin_destination(option, origin, destination),
        _review_budget(option, budget_total),
        _review_preference(option, preferences),
        _review_route(option),
    ]
    passed = all(c.passed for c in checks)
    score = round(sum(c.score for c in checks) / len(checks), 1)
    failed = [c for c in checks if not c.passed]
    summary = (
        "六维审核通过" if passed else "审核未通过：" + "；".join(f"{c.dimension.value}({c.message})" for c in failed)
    )
    return ReviewReport(checks=checks, passed=passed, score=score, summary=summary)


def register_review_tools(toolkit: Toolkit) -> None:
    async def review_itinerary(
        ctx: ToolContext,
        option: dict[str, Any],
        origin: str = "",
        destination: str = "",
        budget_total: float | None = None,
        departure_date: str | None = None,
        return_date: str | None = None,
    ) -> dict[str, Any]:
        model = ItineraryOption.model_validate(option)
        preferences = ctx.state.get("preferences", {}) if ctx is not None and isinstance(ctx.state, dict) else {}
        report = review_option(
            model,
            origin=origin,
            destination=destination,
            budget_total=budget_total,
            preferences=preferences,
            context={"departure_date": departure_date, "return_date": return_date},
        )
        return report.model_dump(mode="json")

    toolkit.add(
        "review_itinerary",
        "对单个行程方案做六维客观审核（完整性/时间/出发目的地/预算/偏好/路径）",
        review_itinerary,
        properties={
            "option": {"type": "object"},
            "origin": {"type": "string"},
            "destination": {"type": "string"},
            "budget_total": {"type": "number"},
            "departure_date": {"type": "string"},
            "return_date": {"type": "string"},
        },
        required=["option"],
        group="review",
    )
