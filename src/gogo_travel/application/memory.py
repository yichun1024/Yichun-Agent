"""Long-term user memory: rule-based extraction, persistence and prompt recall."""

from __future__ import annotations

import re
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from gogo_travel.infrastructure.chat_repositories import MemoryRepository

MEMORY_CATEGORIES: frozenset[str] = frozenset({"preference", "profile", "constraint", "fact"})

# (pattern, category, content template); patterns are ordered from specific to generic.
_PATTERNS: tuple[tuple[re.Pattern[str], str, str], ...] = (
    (
        re.compile(r"我(?:常住|长住|住在|base\s*在|base\s*于)\s*([\u4e00-\u9fa5A-Za-z]{2,20})"),
        "profile",
        "常住城市：{0}",
    ),
    (
        re.compile(r"我的?(?:职级|级别|等级)\s*(?:是|为|:|：)?\s*([A-Za-z]?\d{1,2})"),
        "profile",
        "职级：{0}",
    ),
    (
        re.compile(r"我?(?:不喜欢|讨厌|不吃|忌口)\s*([^，。,.；;！!？?\n]{1,24})"),
        "constraint",
        "不喜欢/忌口：{0}",
    ),
    (
        re.compile(r"我?(?:喜欢|偏好|习惯|倾向)\s*([^，。,.；;！!？?\n]{2,30})"),
        "preference",
        "偏好：{0}",
    ),
    (
        re.compile(r"以后(?:都|请)?(?:帮我)?(?:按|用|选)\s*([^，。,.；;！!？?\n]{2,30})"),
        "preference",
        "默认要求：{0}",
    ),
)

_EXPLICIT = re.compile(r"记住[：:，,\s]*([^。！？!?\n]{2,80})")


def extract_memories(text: str) -> list[tuple[str, str]]:
    """Extract stable preferences/profile facts from a user message (deterministic, no LLM)."""
    cleaned = (text or "").strip()
    if not cleaned:
        return []
    explicit = _EXPLICIT.search(cleaned)
    target = explicit.group(1).strip() if explicit else cleaned
    found: list[tuple[str, str]] = []
    seen: set[str] = set()

    def add(content: str, category: str) -> None:
        normalized = content.strip(" ：:，,")
        if normalized and normalized not in seen:
            seen.add(normalized)
            found.append((normalized, category))
        if len(found) >= 3:
            return

    for pattern, category, template in _PATTERNS:
        for match in pattern.finditer(target):
            add(template.format(match.group(1).strip()), category)
            if len(found) >= 3:
                return found
    if explicit and not found:
        add(target[:80], "fact")
    return found


class MemoryService:
    def __init__(self, session: AsyncSession) -> None:
        self.repo = MemoryRepository(session)

    async def add(self, user_id: str, content: str, category: str = "fact") -> tuple[dict[str, Any], bool]:
        safe_category = category if category in MEMORY_CATEGORIES else "fact"
        return await self.repo.add(
            user_id=user_id, content=content, category=safe_category, source="manual", confidence=1.0
        )

    async def list_memories(self, user_id: str) -> list[dict[str, Any]]:
        return await self.repo.list_by_user(user_id)

    async def remove(self, user_id: str, memory_id: str) -> bool:
        return await self.repo.delete(user_id, memory_id)

    async def clear(self, user_id: str) -> int:
        return await self.repo.clear(user_id)

    async def remember_from_text(self, user_id: str, text: str) -> list[dict[str, Any]]:
        added: list[dict[str, Any]] = []
        for content, category in extract_memories(text):
            item, created = await self.repo.add(
                user_id=user_id, content=content, category=category, source="chat", confidence=0.8
            )
            if created:
                added.append(item)
        return added

    async def recall(self, user_id: str, *, limit: int = 8) -> list[dict[str, Any]]:
        return await self.repo.list_by_user(user_id, limit=limit)

    async def recall_text(self, user_id: str, *, limit: int = 8) -> str:
        items = await self.recall(user_id, limit=limit)
        if not items:
            return ""
        return "\n".join(f"- {item['content']}" for item in items)
