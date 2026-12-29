"""Approval endpoints: my approvals, admin decisions and DingTalk callback."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from gogo_travel.api.deps import AuthUser, get_current_user, get_session, require_admin
from gogo_travel.api.schemas import ApprovalDecisionRequest, DingTalkCallbackRequest
from gogo_travel.application.orders import OrderService
from gogo_travel.core.context import get_request_id
from gogo_travel.core.response import ok, page
from gogo_travel.domain.enums import ApprovalStatus
from gogo_travel.infrastructure.chat_repositories import AuditRepository

router = APIRouter(prefix="/api", tags=["approvals"])


@router.get("/approvals")
async def my_approvals(
    session: AsyncSession = Depends(get_session),
    user: AuthUser = Depends(get_current_user),
) -> dict:
    records = await OrderService(session).my_approvals(user.user_id)
    return ok([r.model_dump(mode="json") for r in records])


@router.get("/admin/approvals")
async def admin_approvals(
    page_num: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    session: AsyncSession = Depends(get_session),
    admin: AuthUser = Depends(require_admin),
) -> dict:
    records, total = await OrderService(session).pending_approvals(page=page_num, page_size=page_size)
    return ok(page([r.model_dump(mode="json") for r in records], total, page_num, page_size))


@router.post("/admin/approvals/{process_instance_id}/decision")
async def decide_approval(
    process_instance_id: str,
    payload: ApprovalDecisionRequest,
    session: AsyncSession = Depends(get_session),
    admin: AuthUser = Depends(require_admin),
) -> dict:
    record = await OrderService(session).decide(
        process_instance_id, decision=ApprovalStatus(payload.decision), remark=payload.remark
    )
    await AuditRepository(session).add(
        action="approval.decision",
        user_id=admin.user_id,
        resource=process_instance_id,
        detail={"decision": payload.decision},
        request_id=get_request_id(),
    )
    return ok(record.model_dump(mode="json"))


@router.post("/callback/dingtalk/approval")
async def dingtalk_callback(
    payload: DingTalkCallbackRequest,
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> dict:
    cache = request.app.state.cache
    event_key = payload.event_id or f"{payload.process_instance_id}:{payload.decision}"
    idem_key = f"dingtalk:approval:{event_key}"
    if await cache.get(idem_key):
        return ok({"duplicate": True})
    record = await OrderService(session).decide(
        payload.process_instance_id, decision=ApprovalStatus(payload.decision), remark=payload.remark or "钉钉审批回调"
    )
    await cache.set(idem_key, True, ttl=24 * 3600)
    return ok({"duplicate": False, "approval": record.model_dump(mode="json")})
