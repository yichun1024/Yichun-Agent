"""Conversation history endpoints (SSE chat endpoint is added with the agent pipeline)."""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, Depends, Header, Query, Request
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from gogo_travel.api.deps import AuthUser, get_current_user, get_session
from gogo_travel.api.schemas import ChatRequest, ChatRespondRequest, ConversationRenameRequest, FeedbackRequest
from gogo_travel.core.errors import AppError
from gogo_travel.core.response import ok, page
from gogo_travel.domain.enums import EventType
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


@router.post("/respond")
async def respond_chat(
    payload: ChatRespondRequest,
    request: Request,
    user: AuthUser = Depends(get_current_user),
) -> dict:
    result = await request.app.state.chat_service.respond(
        payload.session_id, user.user_id, payload.interaction_id, payload.answer
    )
    return ok(result.to_dict())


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


@router.post("/{session_id}/title")
async def regenerate_title(
    session_id: str,
    request: Request,
    user: AuthUser = Depends(get_current_user),
) -> dict:
    title = await request.app.state.chat_service.regenerate_title(session_id, user.user_id)
    return ok({"conversation_id": session_id, "title": title})


@router.get("/{session_id}/suggestions")
async def conversation_suggestions(
    session_id: str,
    request: Request,
    user: AuthUser = Depends(get_current_user),
) -> dict:
    suggestions = await request.app.state.chat_service.suggestions(session_id, user.user_id)
    return ok({"conversation_id": session_id, "suggestions": suggestions})


@router.post("/{session_id}")
async def chat_endpoint(
    session_id: str,
    payload: ChatRequest,
    request: Request,
    user: AuthUser = Depends(get_current_user),
    last_event_id: str | None = Header(default=None, alias="Last-Event-ID"),
) -> object:
    service = request.app.state.chat_service
    if not payload.stream:
        result = await service.handle(session_id, user.user_id, payload.message)
        return ok(result.to_dict())

    bus = request.app.state.bus
    executions = request.app.state.executions

    resume_seq: int | None = None
    raw_resume = last_event_id or request.query_params.get("last_event_id")
    if raw_resume is not None:
        try:
            resume_seq = max(0, int(raw_resume))
        except ValueError:
            resume_seq = None

    task: asyncio.Task[Any] | None = None
    active_task = executions.task_of(session_id)
    active = active_task is not None and not active_task.done()
    if resume_seq is not None:
        replay = bus.replay(session_id, resume_seq)
        terminal = any(e.type in {EventType.DONE.value, EventType.INTERRUPTED.value} for e in replay)
        if not active and not (replay and terminal):
            # Stale cursor with nothing resumable: fall through and treat the call as a new message.
            resume_seq = None

    if resume_seq is not None:
        queue = bus.subscribe(session_id, after_seq=resume_seq)
        task = active_task if active else None
    else:
        bus.clear_history(session_id)
        queue = bus.subscribe(session_id)
        task = asyncio.create_task(service.handle(session_id, user.user_id, payload.message))
        executions.register(session_id, task=task)

    async def event_stream():
        try:
            if task is None:
                # Replay-only resume: the run already finished, flush buffered events and close.
                while not queue.empty():
                    yield queue.get_nowait().to_sse()
                return
            while True:
                if task.done() and queue.empty():
                    break
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=0.2)
                    yield event.to_sse()
                except TimeoutError:
                    if task.done():
                        break
                    yield ": ping\n\n"
            if task.done() and not task.cancelled() and task.exception() is not None:
                error_event = await service.emit_error(session_id)
                yield error_event.to_sse()
        finally:
            bus.unsubscribe(session_id, queue)

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive", "X-Accel-Buffering": "no"},
    )


@router.post("/{session_id}/interrupt")
async def interrupt_chat(
    session_id: str,
    request: Request,
    user: AuthUser = Depends(get_current_user),
) -> dict:
    interrupted = await request.app.state.chat_service.interrupt(session_id)
    return ok({"session_id": session_id, "interrupted": interrupted})
