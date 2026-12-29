"""Booking and preference endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from gogo_travel.api.deps import AuthUser, get_current_user, get_session
from gogo_travel.api.schemas import PreferencesRequest
from gogo_travel.core.errors import AppError
from gogo_travel.core.response import ok, page
from gogo_travel.domain.enums import BookingStatus
from gogo_travel.infrastructure.chat_repositories import PreferenceRepository
from gogo_travel.infrastructure.repositories import BookingRepository

router = APIRouter(prefix="/api", tags=["bookings-preferences"])

PREFERENCE_OPTIONS: dict[str, list[str]] = {
    "seat": ["靠窗", "过道", "不限"],
    "cabin": ["经济舱", "超级经济舱", "公务舱"],
    "hotel_brand": ["全季", "亚朵", "汉庭", "不限"],
    "hotel_level": ["经济型", "舒适型", "高档型", "不限"],
    "meal": ["中式", "西式", "不限"],
    "departure_time": ["早班", "上午", "下午", "晚班", "不限"],
}


@router.get("/bookings")
async def list_bookings(
    biz_type: str | None = None,
    status: str | None = None,
    page_num: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    session: AsyncSession = Depends(get_session),
    user: AuthUser = Depends(get_current_user),
) -> dict:
    status_enum = BookingStatus(status) if status else None
    items, total = await BookingRepository(session).list_by_user(
        user.user_id, biz_type=biz_type, status=status_enum, page=page_num, page_size=page_size
    )
    return ok(page([b.model_dump(mode="json") for b in items], total, page_num, page_size))


@router.post("/bookings/{booking_id}/cancel")
async def cancel_booking(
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


@router.get("/preferences/options")
async def preference_options() -> dict:
    return ok(PREFERENCE_OPTIONS)


@router.get("/preferences")
async def get_preferences(
    session: AsyncSession = Depends(get_session),
    user: AuthUser = Depends(get_current_user),
) -> dict:
    values = await PreferenceRepository(session).get_all(user.user_id)
    return ok({"user_id": user.user_id, "preferences": values})


@router.post("/preferences")
async def set_preferences(
    payload: PreferencesRequest,
    session: AsyncSession = Depends(get_session),
    user: AuthUser = Depends(get_current_user),
) -> dict:
    if len(payload.preferences) > 50:
        raise AppError.bad_request("偏好项过多")
    await PreferenceRepository(session).set(user.user_id, payload.preferences)
    values = await PreferenceRepository(session).get_all(user.user_id)
    return ok({"user_id": user.user_id, "preferences": values})
