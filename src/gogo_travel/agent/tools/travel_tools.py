"""Tool builders for user profile, travel orders, policy, bookings, HITL, destination and reimbursement."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from gogo_travel.agent.runtime.toolkit import ToolContext, Toolkit
from gogo_travel.agent.tools.deps import ToolDeps
from gogo_travel.application.orders import OrderService
from gogo_travel.application.policy import PolicyService, city_tier
from gogo_travel.core.ids import new_id
from gogo_travel.domain.enums import BookingStatus, OrderStatus
from gogo_travel.domain.models import UserProfile
from gogo_travel.infrastructure.repositories import BookingRepository, OrderRepository, UserRepository


def register_user_tools(toolkit: Toolkit, deps: ToolDeps) -> None:
    async def get_my_profile(ctx: ToolContext) -> dict[str, Any]:
        profile = await UserRepository(deps.session).get_profile(deps.user_id)
        if profile is None:
            return {"found": False, "message": "未找到用户档案，请先补充常驻城市与职级"}
        return {"found": True, "profile": profile.model_dump()}

    async def update_my_profile(
        ctx: ToolContext,
        base_city: str | None = None,
        level: str | None = None,
        chinese_name: str | None = None,
        phone: str | None = None,
        email: str | None = None,
    ) -> dict[str, Any]:
        repo = UserRepository(deps.session)
        current = await repo.get_profile(deps.user_id) or UserProfile(user_id=deps.user_id)
        data = current.model_dump()
        for key, value in {
            "base_city": base_city,
            "level": level,
            "chinese_name": chinese_name,
            "phone": phone,
            "email": email,
        }.items():
            if value is not None:
                data[key] = value
        saved = await repo.upsert_profile(UserProfile(**data))
        return {"updated": True, "profile": saved.model_dump()}

    toolkit.add(
        "get_my_profile",
        "查询当前用户的差旅档案（常驻城市、职级、证件、联系方式）",
        get_my_profile,
        group="user",
    )
    toolkit.add(
        "update_my_profile",
        "更新当前用户的差旅档案字段（常驻城市、职级、姓名、手机号、邮箱）",
        update_my_profile,
        properties={
            "base_city": {"type": "string"},
            "level": {"type": "string"},
            "chinese_name": {"type": "string"},
            "phone": {"type": "string"},
            "email": {"type": "string"},
        },
        group="user",
    )


def register_order_tools(toolkit: Toolkit, deps: ToolDeps) -> None:
    async def create_travel_order(
        ctx: ToolContext,
        destination: str,
        departure_city: str,
        departure_date: str,
        return_date: str | None = None,
        purpose: str | None = None,
    ) -> dict[str, Any]:
        service = OrderService(deps.session)
        order, conflicts = await service.create(
            deps.user_id,
            {
                "destination": destination,
                "departure_city": departure_city,
                "departure_date": departure_date,
                "return_date": return_date or departure_date,
                "purpose": purpose,
            },
        )
        return {
            "order": order.model_dump(mode="json"),
            "conflicts": [c.model_dump(mode="json") for c in conflicts],
        }

    async def list_travel_orders(
        ctx: ToolContext,
        status: str | None = None,
    ) -> dict[str, Any]:
        try:
            status_enum = OrderStatus(status) if status else None
        except ValueError:
            return {"error": f"不支持的差旅单状态: {status}"}
        orders, total = await OrderRepository(deps.session).list_by_user(deps.user_id, status=status_enum, page_size=50)
        return {"total": total, "orders": [o.model_dump(mode="json") for o in orders]}

    async def submit_travel_order(ctx: ToolContext, order_id: str) -> dict[str, Any]:
        order = await OrderService(deps.session).submit(order_id, deps.user_id)
        return {"submitted": True, "order": order.model_dump(mode="json")}

    async def cancel_travel_order(ctx: ToolContext, order_id: str) -> dict[str, Any]:
        order = await OrderService(deps.session).cancel(order_id, deps.user_id)
        return {"cancelled": True, "order": order.model_dump(mode="json")}

    async def check_travel_order_conflicts(
        ctx: ToolContext,
        departure_city: str,
        destination: str,
        departure_date: str,
        return_date: str | None = None,
    ) -> dict[str, Any]:
        from gogo_travel.application.conflict import detect_conflicts
        from gogo_travel.domain.models import TravelOrder

        candidate = TravelOrder(
            order_id="__check__",
            user_id=deps.user_id,
            departure_city=departure_city,
            destination=destination,
            departure_date=departure_date,
            return_date=return_date or departure_date,
        )
        active = await OrderRepository(deps.session).list_active_by_user(deps.user_id)
        conflicts = detect_conflicts(candidate, active)
        return {
            "has_conflict": bool(conflicts),
            "highest_severity": max((c.severity.value for c in conflicts), default="NONE"),
            "conflicts": [c.model_dump(mode="json") for c in conflicts],
        }

    toolkit.add(
        "create_travel_order",
        "创建差旅申请单（草稿），并返回与现有生效差旅单的冲突告警",
        create_travel_order,
        properties={
            "destination": {"type": "string"},
            "departure_city": {"type": "string"},
            "departure_date": {"type": "string"},
            "return_date": {"type": "string"},
            "purpose": {"type": "string"},
        },
        required=["destination", "departure_city", "departure_date"],
        group="order",
    )
    toolkit.add(
        "list_travel_orders",
        "查询当前用户的差旅单列表，可按状态过滤（DRAFT/SUBMITTED/APPROVED/REJECTED/COMPLETED/CANCELLED）",
        list_travel_orders,
        properties={"status": {"type": "string"}},
        group="order",
    )
    toolkit.add(
        "submit_travel_order",
        "提交差旅单进入审批流程",
        submit_travel_order,
        properties={"order_id": {"type": "string"}},
        required=["order_id"],
        group="order",
    )
    toolkit.add(
        "cancel_travel_order",
        "取消差旅单（草稿/已提交/已通过状态可取消）",
        cancel_travel_order,
        properties={"order_id": {"type": "string"}},
        required=["order_id"],
        group="order",
    )
    toolkit.add(
        "check_travel_order_conflicts",
        "在创建前检测行程时间重叠与跨城交通衔接冲突",
        check_travel_order_conflicts,
        properties={
            "departure_city": {"type": "string"},
            "destination": {"type": "string"},
            "departure_date": {"type": "string"},
            "return_date": {"type": "string"},
        },
        required=["departure_city", "destination", "departure_date"],
        group="order",
    )


def register_policy_tools(toolkit: Toolkit, deps: ToolDeps) -> None:
    async def query_travel_policy(
        ctx: ToolContext,
        city: str,
        level: str | None = None,
    ) -> dict[str, Any]:
        service = PolicyService(deps.session)
        target_level = level
        if not target_level:
            profile = await UserRepository(deps.session).get_profile(deps.user_id)
            target_level = profile.level if profile else None
        if not target_level:
            return {"found": False, "message": "缺少职级信息，请先补充用户档案或传入 level"}
        rule = await service.get_rule(target_level, city)
        if rule is None:
            return {"found": False, "message": f"未找到 {target_level} 职级在 {city}({city_tier(city)}) 的差旅政策"}
        return {
            "found": True,
            "level": target_level,
            "city": city,
            "city_tier": city_tier(city),
            "rule": rule.model_dump(),
        }

    async def check_travel_policy(
        ctx: ToolContext,
        destination: str,
        departure_city: str = "北京",
        departure_date: str | None = None,
        flight_class: str | None = None,
        train_seat_class: str | None = None,
        hotel_price: float | None = None,
        estimated_total: float | None = None,
    ) -> dict[str, Any]:
        profile = await UserRepository(deps.session).get_profile(deps.user_id)
        if profile is None:
            return {"found": False, "message": "未找到用户档案，无法进行合规校验"}
        result = await PolicyService(deps.session).check(
            profile=profile,
            departure_city=departure_city,
            destination=destination,
            departure_date=departure_date,
            flight_class=flight_class,
            train_seat_class=train_seat_class,
            hotel_price=hotel_price,
            estimated_total=estimated_total,
        )
        return {
            "found": True,
            "allowed": result.allowed,
            "level": result.level,
            "city_tier": result.city_tier,
            "violations": [v.model_dump(mode="json") for v in result.violations],
        }

    toolkit.add(
        "query_travel_policy",
        "查询指定城市/职级的差旅标准（酒店限额、舱位、餐补、审批阈值）",
        query_travel_policy,
        properties={"city": {"type": "string"}, "level": {"type": "string"}},
        required=["city"],
        group="policy",
    )
    toolkit.add(
        "check_travel_policy",
        "按用户职级和城市等级校验具体预订是否合规（舱位/酒店价格/提前天数/审批阈值）",
        check_travel_policy,
        properties={
            "destination": {"type": "string"},
            "departure_city": {"type": "string"},
            "departure_date": {"type": "string"},
            "flight_class": {"type": "string"},
            "train_seat_class": {"type": "string"},
            "hotel_price": {"type": "number"},
            "estimated_total": {"type": "number"},
        },
        required=["destination"],
        group="policy",
    )


def register_booking_tools(toolkit: Toolkit, deps: ToolDeps) -> None:
    async def query_booking_records(
        ctx: ToolContext,
        biz_type: str | None = None,
        status: str | None = None,
    ) -> dict[str, Any]:
        status_enum = None
        if status:
            try:
                status_enum = BookingStatus(status)
            except ValueError:
                return {"error": f"不支持的预订状态: {status}"}
        items, total = await BookingRepository(deps.session).list_by_user(
            deps.user_id, biz_type=biz_type, status=status_enum, page_size=50
        )
        return {"total": total, "bookings": [b.model_dump(mode="json") for b in items]}

    async def cancel_booking_record(ctx: ToolContext, booking_id: str) -> dict[str, Any]:
        repo = BookingRepository(deps.session)
        booking = await repo.get(booking_id)
        if booking is None or booking.user_id != deps.user_id:
            return {"cancelled": False, "message": "预订记录不存在"}
        if booking.status in {BookingStatus.CANCELLED, BookingStatus.REFUNDED, BookingStatus.FAILED}:
            return {"cancelled": False, "message": f"当前状态 {booking.status.value} 不可取消"}
        updated = await repo.update_status(booking_id, BookingStatus.CANCELLED)
        return {"cancelled": True, "booking": updated.model_dump(mode="json") if updated else None}

    toolkit.add(
        "query_booking_records",
        "按用户查询外部预订记录（机票/酒店/火车票等），可按业务类型与状态过滤",
        query_booking_records,
        properties={"biz_type": {"type": "string"}, "status": {"type": "string"}},
        group="booking",
    )
    toolkit.add(
        "cancel_booking_record",
        "取消指定预订记录",
        cancel_booking_record,
        properties={"booking_id": {"type": "string"}},
        required=["booking_id"],
        group="booking",
    )


def register_interaction_tools(toolkit: Toolkit, deps: ToolDeps) -> None:
    async def ask_user(
        ctx: ToolContext,
        question: str,
        kind: str = "text",
        options: list[str] | None = None,
    ) -> dict[str, Any]:
        if kind not in {"text", "select", "multi_select", "confirm", "form", "date", "number"}:
            return {"error": f"不支持的交互类型: {kind}"}
        interaction_id = new_id("ask_")
        session_id = getattr(ctx, "session_id", "")
        pending = {
            "interaction_id": interaction_id,
            "session_id": session_id,
            "kind": kind,
            "question": question,
            "options": options or [],
        }
        if isinstance(ctx.state, dict):
            ctx.state["suspend"] = True
            ctx.state["pending"] = pending
        if deps.bus is not None and session_id:
            from gogo_travel.domain.enums import EventType

            await deps.bus.publish(EventType.USER_INTERACTION, session_id, pending)
        return {"status": "waiting_for_user", **pending}

    toolkit.add(
        "ask_user",
        "向用户发起结构化提问（text/select/multi_select/confirm/form/date/number），并挂起等待回复",
        ask_user,
        properties={
            "question": {"type": "string"},
            "kind": {"type": "string"},
            "options": {"type": "array", "items": {"type": "string"}},
        },
        required=["question"],
        group="interaction",
    )


def register_destination_tools(toolkit: Toolkit, deps: ToolDeps) -> None:
    async def query_weather(ctx: ToolContext, city: str, days: int = 1) -> dict[str, Any]:
        return {
            "city": city,
            "days": days,
            "status": "unavailable",
            "message": "未配置天气 MCP 服务，暂时无法获取实时天气；请检查 GOGO_WEATHER_MCP_ENDPOINT 或稍后重试",
        }

    async def query_destination_news(ctx: ToolContext, city: str, limit: int = 5) -> dict[str, Any]:
        return {
            "city": city,
            "limit": limit,
            "status": "unavailable",
            "items": [],
            "message": "未配置目的地资讯服务，暂时无法获取实时资讯",
        }

    toolkit.add(
        "query_weather",
        "查询城市实时天气与多日预报（需要配置天气 MCP 服务）",
        query_weather,
        properties={"city": {"type": "string"}, "days": {"type": "integer"}},
        required=["city"],
        group="destination",
    )
    toolkit.add(
        "query_destination_news",
        "查询目的地近期新闻与出行提示（需要配置资讯服务）",
        query_destination_news,
        properties={"city": {"type": "string"}, "limit": {"type": "integer"}},
        required=["city"],
        group="destination",
    )


def register_reimbursement_tools(toolkit: Toolkit, deps: ToolDeps) -> None:
    async def create_reimbursement_draft(
        ctx: ToolContext,
        invoice_numbers: list[str],
        amounts: list[float],
        travel_order_id: str | None = None,
        remark: str | None = None,
    ) -> dict[str, Any]:
        if len(invoice_numbers) != len(amounts):
            return {"created": False, "message": "发票号码与金额数量不一致"}
        if any(a <= 0 or a > 100000 for a in amounts):
            return {"created": False, "message": "金额不合法"}
        drafts: list[dict[str, Any]] = (
            ctx.state.setdefault("reimbursement_drafts", []) if isinstance(ctx.state, dict) else []
        )
        seen = {d.get("invoice_number") for d in drafts}
        duplicates = [n for n in invoice_numbers if n in seen]
        if duplicates:
            return {"created": False, "message": f"发票已报销: {', '.join(duplicates)}"}
        draft = {
            "reimbursement_id": new_id("RB"),
            "user_id": deps.user_id,
            "travel_order_id": travel_order_id,
            "items": [
                {"invoice_number": number, "amount": amount}
                for number, amount in zip(invoice_numbers, amounts, strict=True)
            ],
            "total_amount": round(sum(amounts), 2),
            "remark": remark,
            "status": "DRAFT",
            "created_at": datetime.utcnow().isoformat(),
        }
        drafts.append(draft)
        return {"created": True, "reimbursement": draft}

    toolkit.add(
        "create_reimbursement_draft",
        "根据发票号码与金额生成报销单草稿，自动校验金额与重复报销",
        create_reimbursement_draft,
        properties={
            "invoice_numbers": {"type": "array", "items": {"type": "string"}},
            "amounts": {"type": "array", "items": {"type": "number"}},
            "travel_order_id": {"type": "string"},
            "remark": {"type": "string"},
        },
        required=["invoice_numbers", "amounts"],
        group="reimbursement",
    )
