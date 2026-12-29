"""Business repositories (users, orders, approvals, policies, bookings, api keys)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from gogo_travel.domain.enums import ApprovalStatus, BookingStatus, OrderStatus, Role
from gogo_travel.domain.models import (
    ApprovalRecord,
    BookingRecord,
    PolicyRule,
    TravelOrder,
    UserAccount,
    UserProfile,
)
from gogo_travel.infrastructure.tables import (
    ApprovalRecordTable,
    BookingRecordTable,
    TravelOrderTable,
    TravelPolicyRuleTable,
    UserAccountTable,
    UserApiKeyTable,
    UserProfileTable,
)


def _apply(obj: Any, values: dict[str, Any]) -> None:
    for key, value in values.items():
        if value is not None and hasattr(obj, key):
            setattr(obj, key, value)


class UserRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_account_by_username(self, username: str) -> UserAccount | None:
        row = (
            await self.session.execute(select(UserAccountTable).where(UserAccountTable.username == username))
        ).scalar_one_or_none()
        if row is None:
            return None
        return UserAccount(
            id=row.id,
            user_id=row.user_id,
            username=row.username,
            password_hash=row.password,
            real_name=row.real_name,
            role=Role(row.role),
        )

    async def get_account(self, user_id: str) -> UserAccount | None:
        row = (
            await self.session.execute(select(UserAccountTable).where(UserAccountTable.user_id == user_id))
        ).scalar_one_or_none()
        if row is None:
            return None
        return UserAccount(
            id=row.id,
            user_id=row.user_id,
            username=row.username,
            password_hash=row.password,
            real_name=row.real_name,
            role=Role(row.role),
        )

    async def create_account(
        self,
        *,
        user_id: str,
        username: str,
        password_hash: str,
        real_name: str | None = None,
        role: Role = Role.USER,
    ) -> UserAccount:
        row = UserAccountTable(
            user_id=user_id, username=username, password=password_hash, real_name=real_name, role=role.value
        )
        self.session.add(row)
        await self.session.flush()
        return UserAccount(
            id=row.id, user_id=user_id, username=username, password_hash=password_hash, real_name=real_name, role=role
        )

    async def get_profile(self, user_id: str) -> UserProfile | None:
        row = await self.session.get(UserProfileTable, user_id)
        return UserProfile.model_validate(row, from_attributes=True) if row else None

    async def upsert_profile(self, profile: UserProfile) -> UserProfile:
        row = await self.session.get(UserProfileTable, profile.user_id)
        data = profile.model_dump(exclude={"user_id"})
        if row is None:
            row = UserProfileTable(user_id=profile.user_id, **data)
            self.session.add(row)
        else:
            for key, value in data.items():
                setattr(row, key, value)
        await self.session.flush()
        return UserProfile.model_validate(row, from_attributes=True)


class OrderRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def add(self, order: TravelOrder) -> TravelOrder:
        row = TravelOrderTable(**order.model_dump(exclude={"created_at", "updated_at"}))
        row.status = order.status.value
        self.session.add(row)
        await self.session.flush()
        return TravelOrder.model_validate(row, from_attributes=True)

    async def get(self, order_id: str) -> TravelOrder | None:
        row = await self.session.get(TravelOrderTable, order_id)
        return TravelOrder.model_validate(row, from_attributes=True) if row else None

    async def update(self, order_id: str, **changes: Any) -> TravelOrder | None:
        row = await self.session.get(TravelOrderTable, order_id)
        if row is None:
            return None
        for key, value in changes.items():
            if value is not None and hasattr(row, key):
                setattr(row, key, value.value if isinstance(value, OrderStatus) else value)
        row.updated_at = datetime.utcnow()
        await self.session.flush()
        return TravelOrder.model_validate(row, from_attributes=True)

    async def list_by_user(
        self,
        user_id: str,
        *,
        status: OrderStatus | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[TravelOrder], int]:
        stmt = select(TravelOrderTable).where(TravelOrderTable.user_id == user_id)
        count_stmt = select(func.count()).select_from(TravelOrderTable).where(TravelOrderTable.user_id == user_id)
        if status is not None:
            stmt = stmt.where(TravelOrderTable.status == status.value)
            count_stmt = count_stmt.where(TravelOrderTable.status == status.value)
        total = int((await self.session.execute(count_stmt)).scalar_one())
        rows = (
            (
                await self.session.execute(
                    stmt.order_by(TravelOrderTable.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
                )
            )
            .scalars()
            .all()
        )
        return [TravelOrder.model_validate(r, from_attributes=True) for r in rows], total

    async def list_active_by_user(self, user_id: str) -> list[TravelOrder]:
        rows = (
            (
                await self.session.execute(
                    select(TravelOrderTable).where(
                        TravelOrderTable.user_id == user_id,
                        TravelOrderTable.status.in_([OrderStatus.SUBMITTED.value, OrderStatus.APPROVED.value]),
                    )
                )
            )
            .scalars()
            .all()
        )
        return [TravelOrder.model_validate(r, from_attributes=True) for r in rows]


class ApprovalRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def add(self, record: ApprovalRecord) -> ApprovalRecord:
        data = record.model_dump(exclude={"submit_time", "update_time"})
        data["status"] = record.status.value
        row = ApprovalRecordTable(**data)
        self.session.add(row)
        await self.session.flush()
        return ApprovalRecord.model_validate(row, from_attributes=True)

    async def get(self, process_instance_id: str) -> ApprovalRecord | None:
        row = await self.session.get(ApprovalRecordTable, process_instance_id)
        return ApprovalRecord.model_validate(row, from_attributes=True) if row else None

    async def update_status(
        self, process_instance_id: str, status: ApprovalStatus, remark: str | None = None
    ) -> ApprovalRecord | None:
        row = await self.session.get(ApprovalRecordTable, process_instance_id)
        if row is None:
            return None
        row.status = status.value
        if remark is not None:
            row.remark = remark
        row.update_time = datetime.utcnow()
        await self.session.flush()
        return ApprovalRecord.model_validate(row, from_attributes=True)

    async def list_records(
        self,
        *,
        status: ApprovalStatus | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[ApprovalRecord], int]:
        stmt = select(ApprovalRecordTable)
        count_stmt = select(func.count()).select_from(ApprovalRecordTable)
        if status is not None:
            stmt = stmt.where(ApprovalRecordTable.status == status.value)
            count_stmt = count_stmt.where(ApprovalRecordTable.status == status.value)
        total = int((await self.session.execute(count_stmt)).scalar_one())
        rows = (
            (
                await self.session.execute(
                    stmt.order_by(ApprovalRecordTable.submit_time.desc())
                    .offset((page - 1) * page_size)
                    .limit(page_size)
                )
            )
            .scalars()
            .all()
        )
        return [ApprovalRecord.model_validate(r, from_attributes=True) for r in rows], total

    async def list_by_user(self, user_id: str) -> list[ApprovalRecord]:
        rows = (
            (await self.session.execute(select(ApprovalRecordTable).where(ApprovalRecordTable.user_id == user_id)))
            .scalars()
            .all()
        )
        return [ApprovalRecord.model_validate(r, from_attributes=True) for r in rows]


class PolicyRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def add_rule(self, rule: PolicyRule) -> PolicyRule:
        row = TravelPolicyRuleTable(**rule.model_dump(exclude={"id"}))
        self.session.add(row)
        await self.session.flush()
        return PolicyRule.model_validate(row, from_attributes=True)

    async def list_rules(self) -> list[PolicyRule]:
        rows = (await self.session.execute(select(TravelPolicyRuleTable))).scalars().all()
        return [PolicyRule.model_validate(r, from_attributes=True) for r in rows]

    async def get_rule(self, level: int, city_tier: str) -> PolicyRule | None:
        row = (
            await self.session.execute(
                select(TravelPolicyRuleTable)
                .where(
                    TravelPolicyRuleTable.level_min <= level,
                    TravelPolicyRuleTable.level_max >= level,
                    TravelPolicyRuleTable.city_tier == city_tier,
                )
                .limit(1)
            )
        ).scalar_one_or_none()
        return PolicyRule.model_validate(row, from_attributes=True) if row else None

    async def count(self) -> int:
        return int((await self.session.execute(select(func.count()).select_from(TravelPolicyRuleTable))).scalar_one())


class BookingRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def add(self, record: BookingRecord) -> BookingRecord:
        row = BookingRecordTable(**record.model_dump())
        row.biz_type = record.biz_type.value
        row.status = record.status.value
        self.session.add(row)
        await self.session.flush()
        return BookingRecord.model_validate(row, from_attributes=True)

    async def get(self, booking_id: str) -> BookingRecord | None:
        row = (
            await self.session.execute(select(BookingRecordTable).where(BookingRecordTable.booking_id == booking_id))
        ).scalar_one_or_none()
        return BookingRecord.model_validate(row, from_attributes=True) if row else None

    async def find_by_external(self, platform: str, biz_type: str, external_order_no: str) -> BookingRecord | None:
        row = (
            await self.session.execute(
                select(BookingRecordTable).where(
                    BookingRecordTable.platform == platform,
                    BookingRecordTable.biz_type == biz_type,
                    BookingRecordTable.external_order_no == external_order_no,
                )
            )
        ).scalar_one_or_none()
        return BookingRecord.model_validate(row, from_attributes=True) if row else None

    async def list_by_user(
        self,
        user_id: str,
        *,
        biz_type: str | None = None,
        status: BookingStatus | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[BookingRecord], int]:
        base = select(BookingRecordTable).where(BookingRecordTable.user_id == user_id, BookingRecordTable.deleted == 0)
        count_base = (
            select(func.count())
            .select_from(BookingRecordTable)
            .where(BookingRecordTable.user_id == user_id, BookingRecordTable.deleted == 0)
        )
        if biz_type:
            base = base.where(BookingRecordTable.biz_type == biz_type)
            count_base = count_base.where(BookingRecordTable.biz_type == biz_type)
        if status:
            base = base.where(BookingRecordTable.status == status.value)
            count_base = count_base.where(BookingRecordTable.status == status.value)
        total = int((await self.session.execute(count_base)).scalar_one())
        rows = (
            (
                await self.session.execute(
                    base.order_by(BookingRecordTable.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
                )
            )
            .scalars()
            .all()
        )
        return [BookingRecord.model_validate(r, from_attributes=True) for r in rows], total

    async def update_status(
        self, booking_id: str, status: BookingStatus, remark: str | None = None
    ) -> BookingRecord | None:
        row = (
            await self.session.execute(select(BookingRecordTable).where(BookingRecordTable.booking_id == booking_id))
        ).scalar_one_or_none()
        if row is None:
            return None
        row.status = status.value
        if remark is not None:
            row.remark = remark
        row.updated_at = datetime.utcnow()
        await self.session.flush()
        return BookingRecord.model_validate(row, from_attributes=True)


class ApiKeyRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def upsert(self, user_id: str, provider: str, api_key_enc: str) -> None:
        row = (
            await self.session.execute(
                select(UserApiKeyTable).where(UserApiKeyTable.user_id == user_id, UserApiKeyTable.provider == provider)
            )
        ).scalar_one_or_none()
        if row is None:
            self.session.add(UserApiKeyTable(user_id=user_id, provider=provider, api_key_enc=api_key_enc))
        else:
            row.api_key_enc = api_key_enc
        await self.session.flush()

    async def get(self, user_id: str, provider: str) -> str | None:
        row = (
            await self.session.execute(
                select(UserApiKeyTable).where(UserApiKeyTable.user_id == user_id, UserApiKeyTable.provider == provider)
            )
        ).scalar_one_or_none()
        return row.api_key_enc if row else None
