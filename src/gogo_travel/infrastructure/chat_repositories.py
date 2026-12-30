"""Repositories for conversations, messages, agent session state, knowledge, audit and preferences."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from gogo_travel.core.ids import new_id
from gogo_travel.infrastructure.tables import (
    AgentSessionTable,
    AuditLogTable,
    ChatConversationTable,
    ChatMessageTable,
    KnowledgeChunkTable,
    UserMemoryTable,
    UserPreferenceTable,
)


class ConversationRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def ensure(self, conversation_id: str, user_id: str, title: str = "新对话") -> ChatConversationTable:
        row = await self.session.get(ChatConversationTable, conversation_id)
        if row is None:
            row = ChatConversationTable(conversation_id=conversation_id, user_id=user_id, title=title)
            self.session.add(row)
            await self.session.flush()
        return row

    async def get(self, conversation_id: str, user_id: str | None = None) -> ChatConversationTable | None:
        row = await self.session.get(ChatConversationTable, conversation_id)
        if row is None or row.deleted:
            return None
        if user_id is not None and row.user_id != user_id:
            return None
        return row

    async def list_by_user(self, user_id: str, page: int = 1, page_size: int = 20) -> tuple[list[dict[str, Any]], int]:
        count_stmt = (
            select(func.count())
            .select_from(ChatConversationTable)
            .where(ChatConversationTable.user_id == user_id, ChatConversationTable.deleted == 0)
        )
        total = int((await self.session.execute(count_stmt)).scalar_one())
        rows = (
            (
                await self.session.execute(
                    select(ChatConversationTable)
                    .where(ChatConversationTable.user_id == user_id, ChatConversationTable.deleted == 0)
                    .order_by(ChatConversationTable.updated_at.desc())
                    .offset((page - 1) * page_size)
                    .limit(page_size)
                )
            )
            .scalars()
            .all()
        )
        items = [
            {
                "conversation_id": r.conversation_id,
                "title": r.title,
                "created_at": r.created_at.isoformat() if r.created_at else None,
                "updated_at": r.updated_at.isoformat() if r.updated_at else None,
            }
            for r in rows
        ]
        return items, total

    async def rename(self, conversation_id: str, user_id: str, title: str) -> bool:
        row = await self.get(conversation_id, user_id)
        if row is None:
            return False
        row.title = title[:256]
        await self.session.flush()
        return True

    async def soft_delete(self, conversation_id: str, user_id: str) -> bool:
        row = await self.get(conversation_id, user_id)
        if row is None:
            return False
        row.deleted = 1
        await self.session.flush()
        return True

    async def touch(self, conversation_id: str) -> None:
        row = await self.session.get(ChatConversationTable, conversation_id)
        if row is not None:
            row.updated_at = datetime.utcnow()


class MessageRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def add(
        self,
        *,
        conversation_id: str,
        role: str,
        content: str,
        agent_name: str | None = None,
        extra: dict[str, Any] | None = None,
        message_id: str | None = None,
    ) -> str:
        mid = message_id or new_id("msg_")
        self.session.add(
            ChatMessageTable(
                message_id=mid,
                conversation_id=conversation_id,
                role=role,
                content=content,
                agent_name=agent_name,
                extra=extra,
            )
        )
        await self.session.flush()
        return mid

    async def list_by_conversation(self, conversation_id: str, limit: int = 200) -> list[dict[str, Any]]:
        rows = (
            (
                await self.session.execute(
                    select(ChatMessageTable)
                    .where(ChatMessageTable.conversation_id == conversation_id, ChatMessageTable.deleted == 0)
                    .order_by(ChatMessageTable.created_at.asc())
                    .limit(limit)
                )
            )
            .scalars()
            .all()
        )
        return [
            {
                "message_id": r.message_id,
                "conversation_id": r.conversation_id,
                "role": r.role,
                "content": r.content,
                "agent_name": r.agent_name,
                "extra": r.extra,
                "feedback": r.feedback,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in rows
        ]

    async def first_user_content(self, conversation_id: str) -> str | None:
        stmt = (
            select(ChatMessageTable.content)
            .where(
                ChatMessageTable.conversation_id == conversation_id,
                ChatMessageTable.role == "user",
                ChatMessageTable.deleted == 0,
            )
            .order_by(ChatMessageTable.created_at.asc(), ChatMessageTable.message_id.asc())
            .limit(1)
        )
        value = (await self.session.execute(stmt)).scalar_one_or_none()
        return str(value) if value else None

    async def conversation_id_of(self, message_id: str) -> str | None:
        row = await self.session.get(ChatMessageTable, message_id)
        return row.conversation_id if row is not None else None

    async def set_feedback(self, message_id: str, feedback: str) -> bool:
        row = await self.session.get(ChatMessageTable, message_id)
        if row is None:
            return False
        row.feedback = feedback
        row.feedback_at = datetime.utcnow()
        await self.session.flush()
        return True


class SessionRepository:
    """Key/value agent session state stored as JSON in agentscope_session (compatible layout)."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def load(self, session_id: str, state_key: str = "state") -> dict[str, Any] | None:
        row = await self.session.get(AgentSessionTable, (session_id, state_key, 0))
        if row is None:
            return None
        try:
            data = json.loads(row.state_data)
        except json.JSONDecodeError:
            return None
        return data if isinstance(data, dict) else None

    async def save(self, session_id: str, state_key: str, state: dict[str, Any]) -> None:
        payload = json.dumps(state, ensure_ascii=False, default=str)
        row = await self.session.get(AgentSessionTable, (session_id, state_key, 0))
        if row is None:
            self.session.add(
                AgentSessionTable(session_id=session_id, state_key=state_key, item_index=0, state_data=payload)
            )
        else:
            row.state_data = payload
            row.updated_at = datetime.utcnow()
        await self.session.flush()

    async def delete(self, session_id: str) -> None:
        rows = (
            (await self.session.execute(select(AgentSessionTable).where(AgentSessionTable.session_id == session_id)))
            .scalars()
            .all()
        )
        for row in rows:
            await self.session.delete(row)
        await self.session.flush()


class KnowledgeRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def add_chunk(
        self,
        *,
        kb_name: str,
        chunk_id: str,
        content: str,
        content_hash: str,
        embedding: list[float] | None,
        meta: dict[str, Any] | None = None,
    ) -> None:
        exists = (
            await self.session.execute(select(KnowledgeChunkTable.id).where(KnowledgeChunkTable.chunk_id == chunk_id))
        ).scalar_one_or_none()
        if exists is not None:
            return
        self.session.add(
            KnowledgeChunkTable(
                kb_name=kb_name,
                chunk_id=chunk_id,
                content=content,
                content_hash=content_hash,
                embedding=embedding,
                meta=meta,
            )
        )
        await self.session.flush()

    async def list_chunks(self, kb_name: str | None = None) -> list[KnowledgeChunkTable]:
        stmt = select(KnowledgeChunkTable)
        if kb_name:
            stmt = stmt.where(KnowledgeChunkTable.kb_name == kb_name)
        return list((await self.session.execute(stmt.order_by(KnowledgeChunkTable.id.asc()))).scalars().all())

    async def count(self, kb_name: str | None = None) -> int:
        stmt = select(func.count()).select_from(KnowledgeChunkTable)
        if kb_name:
            stmt = stmt.where(KnowledgeChunkTable.kb_name == kb_name)
        return int((await self.session.execute(stmt)).scalar_one())


class AuditRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def add(
        self,
        *,
        action: str,
        user_id: str | None = None,
        resource: str | None = None,
        detail: dict[str, Any] | None = None,
        request_id: str | None = None,
    ) -> None:
        self.session.add(
            AuditLogTable(user_id=user_id, action=action, resource=resource, detail=detail, request_id=request_id)
        )
        await self.session.flush()

    async def list_recent(self, limit: int = 100) -> list[AuditLogTable]:
        rows = (
            (await self.session.execute(select(AuditLogTable).order_by(AuditLogTable.id.desc()).limit(limit)))
            .scalars()
            .all()
        )
        return list(rows)

    @staticmethod
    def to_dict(row: AuditLogTable) -> dict[str, Any]:
        return {
            "id": row.id,
            "user_id": row.user_id,
            "action": row.action,
            "resource": row.resource,
            "detail": row.detail,
            "request_id": row.request_id,
            "created_at": row.created_at.isoformat() if row.created_at else None,
        }

    async def list_filtered(
        self,
        *,
        action: str | None = None,
        user_id: str | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[dict[str, Any]], int]:
        conditions = []
        if action:
            conditions.append(AuditLogTable.action == action)
        if user_id:
            conditions.append(AuditLogTable.user_id == user_id)
        count_stmt = select(func.count()).select_from(AuditLogTable)
        stmt = select(AuditLogTable)
        for condition in conditions:
            count_stmt = count_stmt.where(condition)
            stmt = stmt.where(condition)
        total = int((await self.session.execute(count_stmt)).scalar_one())
        rows = (
            (
                await self.session.execute(
                    stmt.order_by(AuditLogTable.id.desc()).offset((page - 1) * page_size).limit(page_size)
                )
            )
            .scalars()
            .all()
        )
        return [self.to_dict(row) for row in rows], total


class PreferenceRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_all(self, user_id: str) -> dict[str, str]:
        rows = (
            (await self.session.execute(select(UserPreferenceTable).where(UserPreferenceTable.user_id == user_id)))
            .scalars()
            .all()
        )
        return {r.pref_key: r.pref_value or "" for r in rows}

    async def set(self, user_id: str, values: dict[str, str]) -> None:
        for key, value in values.items():
            row = await self.session.get(UserPreferenceTable, (user_id, key))
            if row is None:
                self.session.add(
                    UserPreferenceTable(user_id=user_id, pref_key=key, pref_value=value[:512], active=True)
                )
            else:
                row.pref_value = value[:512]
        await self.session.flush()


class MemoryRepository:
    """Long-term user memory store with content-hash de-duplication and soft deletion."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    @staticmethod
    def _content_hash(content: str) -> str:
        normalized = " ".join(content.strip().lower().split())
        return hashlib.sha256(normalized.encode("utf-8")).hexdigest()

    @staticmethod
    def to_dict(row: UserMemoryTable) -> dict[str, Any]:
        return {
            "memory_id": row.memory_id,
            "content": row.content,
            "category": row.category,
            "source": row.source,
            "confidence": row.confidence,
            "created_at": row.created_at.isoformat() if row.created_at else None,
            "updated_at": row.updated_at.isoformat() if row.updated_at else None,
        }

    async def add(
        self,
        *,
        user_id: str,
        content: str,
        category: str = "fact",
        source: str = "manual",
        confidence: float = 1.0,
    ) -> tuple[dict[str, Any], bool]:
        cleaned = " ".join(content.strip().split())[:500]
        digest = self._content_hash(cleaned)
        existing = (
            await self.session.execute(
                select(UserMemoryTable).where(
                    UserMemoryTable.user_id == user_id, UserMemoryTable.content_hash == digest
                )
            )
        ).scalar_one_or_none()
        if existing is not None:
            reactivated = not existing.active
            if reactivated:
                existing.active = True
                existing.updated_at = datetime.utcnow()
                await self.session.flush()
            return self.to_dict(existing), reactivated
        row = UserMemoryTable(
            memory_id=new_id("mem_"),
            user_id=user_id,
            content=cleaned,
            content_hash=digest,
            category=category,
            source=source,
            confidence=confidence,
            active=True,
        )
        self.session.add(row)
        await self.session.flush()
        return self.to_dict(row), True

    async def list_by_user(self, user_id: str, *, limit: int | None = None) -> list[dict[str, Any]]:
        stmt = (
            select(UserMemoryTable)
            .where(UserMemoryTable.user_id == user_id, UserMemoryTable.active.is_(True))
            .order_by(UserMemoryTable.created_at.desc(), UserMemoryTable.id.desc())
        )
        if limit is not None:
            stmt = stmt.limit(limit)
        rows = (await self.session.execute(stmt)).scalars().all()
        return [self.to_dict(row) for row in rows]

    async def delete(self, user_id: str, memory_id: str) -> bool:
        row = (
            await self.session.execute(
                select(UserMemoryTable).where(
                    UserMemoryTable.memory_id == memory_id,
                    UserMemoryTable.user_id == user_id,
                    UserMemoryTable.active.is_(True),
                )
            )
        ).scalar_one_or_none()
        if row is None:
            return False
        row.active = False
        row.updated_at = datetime.utcnow()
        await self.session.flush()
        return True

    async def clear(self, user_id: str) -> int:
        rows = (
            (
                await self.session.execute(
                    select(UserMemoryTable).where(UserMemoryTable.user_id == user_id, UserMemoryTable.active.is_(True))
                )
            )
            .scalars()
            .all()
        )
        for row in rows:
            row.active = False
            row.updated_at = datetime.utcnow()
        await self.session.flush()
        return len(rows)
