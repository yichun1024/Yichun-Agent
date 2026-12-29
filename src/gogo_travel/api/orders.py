"""Travel order endpoints (plus /api/my-travel compatibility aliases)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import HTMLResponse
from sqlalchemy.ext.asyncio import AsyncSession

from gogo_travel.api.deps import AuthUser, get_current_user, get_session
from gogo_travel.api.schemas import OrderCreateRequest, OrderUpdateRequest
from gogo_travel.application.orders import OrderService
from gogo_travel.core.context import get_request_id
from gogo_travel.core.errors import AppError
from gogo_travel.core.response import ok, page
from gogo_travel.domain.enums import BookingStatus, OrderStatus
from gogo_travel.infrastructure.chat_repositories import AuditRepository
from gogo_travel.infrastructure.repositories import BookingRepository

router = APIRouter(prefix="/api/orders", tags=["orders"])
my_travel_router = APIRouter(prefix="/api/my-travel", tags=["my-travel"])


@router.post("")
async def create_order(
    payload: OrderCreateRequest,
    session: AsyncSession = Depends(get_session),
    user: AuthUser = Depends(get_current_user),
) -> dict:
    service = OrderService(session)
    order, conflicts = await service.create(user.user_id, payload.model_dump(exclude_none=True))
    await AuditRepository(session).add(
        action="order.create", user_id=user.user_id, resource=order.order_id, request_id=get_request_id()
    )
    return ok({"order": order.model_dump(mode="json"), "conflicts": [c.model_dump(mode="json") for c in conflicts]})


@router.get("")
async def list_orders(
    status_filter: str | None = Query(default=None, alias="status"),
    page_num: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    session: AsyncSession = Depends(get_session),
    user: AuthUser = Depends(get_current_user),
) -> dict:
    status: OrderStatus | None = OrderStatus(status_filter) if status_filter else None
    orders, total = await OrderService(session).list_orders(
        user.user_id, status=status, page=page_num, page_size=page_size
    )
    return ok(page([o.model_dump(mode="json") for o in orders], total, page_num, page_size))


@router.get("/{order_id}")
async def get_order(
    order_id: str,
    session: AsyncSession = Depends(get_session),
    user: AuthUser = Depends(get_current_user),
) -> dict:
    order = await OrderService(session).get(order_id, user.user_id)
    return ok(order.model_dump(mode="json"))


@router.patch("/{order_id}")
async def update_order(
    order_id: str,
    payload: OrderUpdateRequest,
    session: AsyncSession = Depends(get_session),
    user: AuthUser = Depends(get_current_user),
) -> dict:
    order = await OrderService(session).update(order_id, user.user_id, payload.model_dump(exclude_none=True))
    return ok(order.model_dump(mode="json"))


@router.post("/{order_id}/submit")
async def submit_order(
    order_id: str,
    session: AsyncSession = Depends(get_session),
    user: AuthUser = Depends(get_current_user),
) -> dict:
    order = await OrderService(session).submit(order_id, user.user_id)
    await AuditRepository(session).add(
        action="order.submit", user_id=user.user_id, resource=order_id, request_id=get_request_id()
    )
    return ok(order.model_dump(mode="json"))


@router.post("/{order_id}/cancel")
async def cancel_order(
    order_id: str,
    session: AsyncSession = Depends(get_session),
    user: AuthUser = Depends(get_current_user),
) -> dict:
    order = await OrderService(session).cancel(order_id, user.user_id)
    await AuditRepository(session).add(
        action="order.cancel", user_id=user.user_id, resource=order_id, request_id=get_request_id()
    )
    return ok(order.model_dump(mode="json"))


# ---------------- /api/my-travel compatibility layer ----------------


@my_travel_router.get("/orders")
async def my_travel_orders(
    status_filter: str | None = Query(default=None, alias="status"),
    page_num: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    session: AsyncSession = Depends(get_session),
    user: AuthUser = Depends(get_current_user),
) -> dict:
    status = OrderStatus(status_filter) if status_filter else None
    orders, total = await OrderService(session).list_orders(
        user.user_id, status=status, page=page_num, page_size=page_size
    )
    return ok(page([o.model_dump(mode="json") for o in orders], total, page_num, page_size))


@my_travel_router.get("/orders/{order_id}")
async def my_travel_order_detail(
    order_id: str,
    session: AsyncSession = Depends(get_session),
    user: AuthUser = Depends(get_current_user),
) -> dict:
    order = await OrderService(session).get(order_id, user.user_id)
    return ok(order.model_dump(mode="json"))


@my_travel_router.get("/plan-html/{order_id}", response_class=HTMLResponse)
async def plan_html(
    order_id: str,
    request: Request,
    session: AsyncSession = Depends(get_session),
    user: AuthUser = Depends(get_current_user),
) -> HTMLResponse:
    order = await OrderService(session).get(order_id, user.user_id)
    if not order.plan_html_url:
        raise AppError.not_found("该差旅单暂无行程方案")
    html = await request.app.state.storage.get_text(order.plan_html_url)
    if html is None:
        raise AppError.not_found("行程方案文件不存在")
    return HTMLResponse(content=html)


@my_travel_router.post("/bookings/{booking_id}/cancel")
async def my_travel_cancel_booking(
    booking_id: str,
    session: AsyncSession = Depends(get_session),
    user: AuthUser = Depends(get_current_user),
) -> dict:
    repo = BookingRepository(session)
    booking = await repo.get(booking_id)
    if booking is None:
        raise AppError.not_found("预订记录不存在")
    if booking.user_id != user.user_id:
        raise AppError.forbidden("无权操作该预订")
    if booking.status in {BookingStatus.CANCELLED, BookingStatus.REFUNDED, BookingStatus.FAILED}:
        raise AppError.conflict("当前预订状态不可取消")
    updated = await repo.update_status(booking_id, BookingStatus.CANCELLED)
    return ok(updated.model_dump(mode="json") if updated else None)
