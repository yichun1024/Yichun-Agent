"""Travel order application service: lifecycle, conflict check and approval linkage."""

from __future__ import annotations

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from gogo_travel.application.conflict import detect_conflicts
from gogo_travel.core.errors import AppError
from gogo_travel.core.ids import new_id
from gogo_travel.domain.enums import ApprovalStatus, OrderStatus
from gogo_travel.domain.models import ApprovalRecord, OrderConflict, TravelOrder
from gogo_travel.infrastructure.repositories import ApprovalRepository, OrderRepository

ALLOWED_ORDER_FIELDS = {
    "destination",
    "departure_city",
    "departure_date",
    "return_date",
    "purpose",
    "plan_html_url",
}


class OrderService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.orders = OrderRepository(session)
        self.approvals = ApprovalRepository(session)

    async def create(self, user_id: str, data: dict[str, Any]) -> tuple[TravelOrder, list[OrderConflict]]:
        order = TravelOrder(
            order_id=new_id("TO"),
            user_id=user_id,
            destination=data.get("destination"),
            departure_city=data.get("departure_city"),
            departure_date=data.get("departure_date"),
            return_date=data.get("return_date") or data.get("departure_date"),
            purpose=data.get("purpose"),
            status=OrderStatus.DRAFT,
        )
        if order.return_date and order.departure_date and order.return_date < order.departure_date:
            raise AppError.bad_request("返回日期不能早于出发日期")
        await self.orders.add(order)
        active = await self.orders.list_active_by_user(user_id)
        conflicts = detect_conflicts(order, active)
        return order, conflicts

    async def get(self, order_id: str, user_id: str, *, is_admin: bool = False) -> TravelOrder:
        order = await self.orders.get(order_id)
        if order is None:
            raise AppError.not_found("差旅单不存在")
        if not is_admin and order.user_id != user_id:
            raise AppError.forbidden("无权访问该差旅单")
        return order

    async def list_orders(
        self,
        user_id: str,
        *,
        status: OrderStatus | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[TravelOrder], int]:
        return await self.orders.list_by_user(user_id, status=status, page=page, page_size=page_size)

    async def update(self, order_id: str, user_id: str, changes: dict[str, Any]) -> TravelOrder:
        order = await self.get(order_id, user_id)
        if order.status != OrderStatus.DRAFT:
            raise AppError.conflict("仅草稿状态的差旅单可修改")
        payload = {k: v for k, v in changes.items() if k in ALLOWED_ORDER_FIELDS}
        updated = await self.orders.update(order_id, **payload)
        if updated is None:
            raise AppError.not_found("差旅单不存在")
        return updated

    async def submit(self, order_id: str, user_id: str) -> TravelOrder:
        order = await self.get(order_id, user_id)
        if order.status != OrderStatus.DRAFT:
            raise AppError.conflict("仅草稿状态的差旅单可提交审批")
        if not order.departure_city or not order.destination or not order.departure_date:
            raise AppError.bad_request("请先补全出发城市、目的地和出发日期")
        approval = ApprovalRecord(
            process_instance_id=new_id("AP"),
            user_id=user_id,
            title=f"差旅申请：{order.departure_city}→{order.destination}",
            status=ApprovalStatus.PENDING,
            approval_form=order.model_dump(mode="json"),
            order_id=order_id,
        )
        await self.approvals.add(approval)
        updated = await self.orders.update(
            order_id, status=OrderStatus.SUBMITTED, approval_id=approval.process_instance_id
        )
        if updated is None:
            raise AppError.not_found("差旅单不存在")
        return updated

    async def decide(
        self, process_instance_id: str, *, decision: ApprovalStatus, remark: str | None = None
    ) -> ApprovalRecord:
        approval = await self.approvals.get(process_instance_id)
        if approval is None:
            raise AppError.not_found("审批记录不存在")
        if approval.status != ApprovalStatus.PENDING:
            raise AppError.conflict("该审批已处理，不能重复决策")
        if decision not in {ApprovalStatus.APPROVED, ApprovalStatus.REJECTED}:
            raise AppError.bad_request("decision 仅支持 APPROVED 或 REJECTED")
        updated = await self.approvals.update_status(process_instance_id, decision, remark=remark)
        if updated is None:
            raise AppError.not_found("审批记录不存在")
        if approval.order_id:
            order = await self.orders.get(approval.order_id)
            if order is not None and order.status == OrderStatus.SUBMITTED:
                new_status = OrderStatus.APPROVED if decision == ApprovalStatus.APPROVED else OrderStatus.REJECTED
                await self.orders.update(approval.order_id, status=new_status)
        return updated

    async def cancel(self, order_id: str, user_id: str, *, is_admin: bool = False) -> TravelOrder:
        order = await self.get(order_id, user_id, is_admin=is_admin)
        if order.status in {OrderStatus.COMPLETED, OrderStatus.CANCELLED, OrderStatus.REJECTED}:
            raise AppError.conflict("当前状态不可取消")
        if order.approval_id:
            approval = await self.approvals.get(order.approval_id)
            if approval is not None and approval.status == ApprovalStatus.PENDING:
                await self.approvals.update_status(order.approval_id, ApprovalStatus.CANCELLED, remark="差旅单已取消")
        updated = await self.orders.update(order_id, status=OrderStatus.CANCELLED)
        if updated is None:
            raise AppError.not_found("差旅单不存在")
        return updated

    async def my_approvals(self, user_id: str) -> list[ApprovalRecord]:
        return await self.approvals.list_by_user(user_id)

    async def pending_approvals(self, *, page: int = 1, page_size: int = 20) -> tuple[list[ApprovalRecord], int]:
        return await self.approvals.list_records(status=ApprovalStatus.PENDING, page=page, page_size=page_size)
