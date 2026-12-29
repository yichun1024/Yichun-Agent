"""Conversation history endpoints (SSE chat endpoint is added with the agent pipeline)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from gogo_travel.api.deps import AuthUser, get_current_user, get_session
from gogo_travel.api.schemas import ConversationRenameRequest, FeedbackRequest
from gogo_travel.core.errors import AppError
from gogo_travel.core.response import ok, page
from gogo_travel.infrastructure.chat_repositories import ConversationRepository, MessageRepository

router = APIRouter(prefix="/api/chat", tags=["chat"])


@router.get("/conversations")
async def list_conversations(
    page_num: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    session: AsyncSession = Depends(get_session),
    user: AuthUser = Depends(get_current_user),
) -> dict:
    items, total = await ConversationRepository(session).list_by_user(user.user_id, page=page_num, page_size=page_size)
    return ok(page(items, total, page_num, page_size))


async def _own_conversation(session: AsyncSession, conversation_id: str, user_id: str) -> None:
    conversation = await ConversationRepository(session).get(conversation_id)
    if conversation is not None and conversation.user_id != user_id:
        raise AppError.forbidden("无权访问该会话")


@router.get("/{session_id}/messages")
async def list_messages(
    session_id: str,
    limit: int = Query(default=200, ge=1, le=500),
    session: AsyncSession = Depends(get_session),
    user: AuthUser = Depends(get_current_user),
) -> dict:
    await _own_conversation(session, session_id, user.user_id)
    messages = await MessageRepository(session).list_by_conversation(session_id, limit=limit)
    return ok(messages)


@router.patch("/{session_id}")
async def rename_conversation(
    session_id: str,
    payload: ConversationRenameRequest,
    session: AsyncSession = Depends(get_session),
    user: AuthUser = Depends(get_current_user),
) -> dict:
    if not await ConversationRepository(session).rename(session_id, user.user_id, payload.title):
        raise AppError.not_found("会话不存在")
    return ok({"conversation_id": session_id, "title": payload.title})


@router.delete("/{session_id}")
async def delete_conversation(
    session_id: str,
    session: AsyncSession = Depends(get_session),
    user: AuthUser = Depends(get_current_user),
) -> dict:
    if not await ConversationRepository(session).soft_delete(session_id, user.user_id):
        raise AppError.not_found("会话不存在")
    return ok({"conversation_id": session_id, "deleted": True})


@router.post("/messages/{message_id}/feedback")
async def message_feedback(
    message_id: str,
    payload: FeedbackRequest,
    session: AsyncSession = Depends(get_session),
    user: AuthUser = Depends(get_current_user),
) -> dict:
    messages = MessageRepository(session)
    conversation_id = await messages.conversation_id_of(message_id)
    if conversation_id is None:
        raise AppError.not_found("消息不存在")
    conversation = await ConversationRepository(session).get(conversation_id)
    if conversation is None or conversation.user_id != user.user_id:
        raise AppError.forbidden("无权操作该消息")
    await messages.set_feedback(message_id, payload.feedback)
    return ok({"message_id": message_id, "feedback": payload.feedback})
