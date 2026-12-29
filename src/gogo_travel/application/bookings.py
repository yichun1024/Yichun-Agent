"""Booking service: idempotent persistence of external booking results."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from gogo_travel.core.ids import new_id
from gogo_travel.domain.enums import BookingStatus, BookingType
from gogo_travel.domain.models import BookingRecord
from gogo_travel.infrastructure.repositories import BookingRepository


class BookingService:
    def __init__(self, session: AsyncSession) -> None:
        self.repo = BookingRepository(session)

    async def record_external(
        self,
        *,
        user_id: str,
        platform: str,
        biz_type: str,
        external_order_no: str,
        status: str = "CONFIRMED",
        title: str | None = None,
        total_amount: float | None = None,
        conversation_id: str | None = None,
        travel_order_id: str | None = None,
        booked_at: datetime | None = None,
        contact_name: str | None = None,
        contact_phone: str | None = None,
    ) -> BookingRecord:
        """Insert or update a booking keyed by (platform, biz_type, external_order_no)."""
        booking_type = BookingType(biz_type.upper())
        booking_status = BookingStatus(status.upper())
        existing = await self.repo.find_by_external(platform, booking_type.value, external_order_no)
        if existing is not None:
            if existing.status != booking_status:
                updated = await self.repo.update_status(existing.booking_id, booking_status)
                if updated is not None:
                    return updated
            return existing
        record = BookingRecord(
            booking_id=new_id("BK_"),
            user_id=user_id,
            conversation_id=conversation_id,
            travel_order_id=travel_order_id,
            biz_type=booking_type,
            platform=platform,
            external_order_no=external_order_no,
            status=booking_status,
            title=title,
            total_amount=total_amount,
            contact_name=contact_name,
            contact_phone=contact_phone,
            booked_at=booked_at or datetime.utcnow(),
        )
        return await self.repo.add(record)

    async def list_user_bookings(self, user_id: str, **filters: Any) -> tuple[list[BookingRecord], int]:
        return await self.repo.list_by_user(user_id, **filters)
