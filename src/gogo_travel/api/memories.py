"""Long-term memory management endpoints (per-user, tenant isolated)."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from gogo_travel.api.deps import AuthUser, get_current_user, get_session
from gogo_travel.api.schemas import MemoryCreateRequest
from gogo_travel.application.memory import MemoryService
from gogo_travel.core.errors import AppError
from gogo_travel.core.response import ok

router = APIRouter(prefix="/api/memories", tags=["memories"])


@router.get("")
async def list_memories(
    session: AsyncSession = Depends(get_session),
    user: AuthUser = Depends(get_current_user),
) -> dict:
    items = await MemoryService(session).list_memories(user.user_id)
    return ok({"items": items, "total": len(items)})


@router.post("")
async def create_memory(
    payload: MemoryCreateRequest,
    session: AsyncSession = Depends(get_session),
    user: AuthUser = Depends(get_current_user),
) -> dict:
    item, created = await MemoryService(session).add(user.user_id, payload.content, payload.category)
    return ok({"memory": item, "created": created})


@router.delete("/{memory_id}")
async def delete_memory(
    memory_id: str,
    session: AsyncSession = Depends(get_session),
    user: AuthUser = Depends(get_current_user),
) -> dict:
    if not await MemoryService(session).remove(user.user_id, memory_id):
        raise AppError.not_found("记忆不存在")
    return ok({"memory_id": memory_id, "deleted": True})


@router.delete("")
async def clear_memories(
    session: AsyncSession = Depends(get_session),
    user: AuthUser = Depends(get_current_user),
) -> dict:
    deleted = await MemoryService(session).clear(user.user_id)
    return ok({"deleted": deleted})
