"""Travel order conflict detection: overlapping dates and cross-city transit feasibility."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta

from gogo_travel.domain.enums import Severity
from gogo_travel.domain.models import OrderConflict, TravelOrder

# Typical travel hours between major city pairs (rail/flight blended, conservative).
TRANSIT_HOURS: dict[tuple[str, str], float] = {
    ("北京", "上海"): 4.5,
    ("上海", "北京"): 4.5,
    ("上海", "杭州"): 1.0,
    ("杭州", "上海"): 1.0,
    ("北京", "天津"): 0.6,
    ("天津", "北京"): 0.6,
    ("广州", "深圳"): 0.5,
    ("深圳", "广州"): 0.5,
    ("北京", "深圳"): 3.5,
    ("深圳", "北京"): 3.5,
    ("上海", "深圳"): 2.5,
    ("深圳", "上海"): 2.5,
    ("成都", "重庆"): 1.5,
    ("重庆", "成都"): 1.5,
    ("北京", "成都"): 3.0,
    ("成都", "北京"): 3.0,
}
DEFAULT_TRANSIT_HOURS = 3.0
RETURN_TIME = time(18, 0)
DEPART_TIME = time(9, 0)


def transit_hours(city_a: str | None, city_b: str | None) -> float:
    if not city_a or not city_b:
        return 0.0
    a, b = city_a.strip(), city_b.strip()
    if a == b:
        return 0.0
    return TRANSIT_HOURS.get((a, b), DEFAULT_TRANSIT_HOURS)


def _parse(date_str: str | None) -> date | None:
    if not date_str:
        return None
    try:
        return date.fromisoformat(date_str[:10])
    except ValueError:
        return None


def detect_conflicts(new_order: TravelOrder, existing_orders: list[TravelOrder]) -> list[OrderConflict]:
    conflicts: list[OrderConflict] = []
    parsed_dep = _parse(new_order.departure_date)
    if parsed_dep is None:
        return conflicts
    new_dep = parsed_dep
    new_ret = _parse(new_order.return_date) or new_dep

    for other in existing_orders:
        if other.order_id == new_order.order_id:
            continue
        o_dep = _parse(other.departure_date)
        o_ret = _parse(other.return_date) or o_dep
        if o_dep is None or o_ret is None:
            continue

        # 1) date overlap
        if new_dep <= o_ret and o_dep <= new_ret:
            same_city = (new_order.destination or "") == (other.destination or "")
            conflicts.append(
                OrderConflict(
                    severity=Severity.HIGH if same_city else Severity.MEDIUM,
                    conflict_type="same_city_overlap" if same_city else "time_overlap",
                    message=(
                        f"与差旅单 {other.order_id} 时间重叠"
                        + ("（同一目的地，疑似重复出差）" if same_city else "（不同目的地，注意行程冲突）")
                    ),
                    related_order_id=other.order_id,
                )
            )

        # 2) cross-city transit feasibility: new departure vs previous return
        if other.destination and new_order.departure_city and new_order.departure_city != other.destination:
            prev_end = datetime.combine(o_ret, RETURN_TIME)
            new_start = datetime.combine(new_dep, DEPART_TIME)
            gap_hours = (new_start - prev_end).total_seconds() / 3600
            need = transit_hours(other.destination, new_order.departure_city)
            if gap_hours < need:
                conflicts.append(
                    OrderConflict(
                        severity=Severity.HIGH,
                        conflict_type="transit_insufficient",
                        message=(
                            f"{other.destination}→{new_order.departure_city} 预计需 {need} 小时，"
                            f"与差旅单 {other.order_id} 仅间隔 {max(gap_hours, 0):.1f} 小时"
                        ),
                        related_order_id=other.order_id,
                    )
                )
            elif new_start.date() == prev_end.date() and gap_hours >= need:
                conflicts.append(
                    OrderConflict(
                        severity=Severity.LOW,
                        conflict_type="same_day_transit",
                        message=f"与差旅单 {other.order_id} 同日衔接，建议预留缓冲时间",
                        related_order_id=other.order_id,
                    )
                )
    return conflicts


def next_day(date_str: str) -> str:
    d = _parse(date_str)
    if d is None:
        return date_str
    return (d + timedelta(days=1)).isoformat()
