"""Session state management: message history, active agent, pending interactions."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from gogo_travel.agent.runtime.message import Msg, trim_history


@dataclass
class SessionState:
    session_id: str
    messages: list[Msg] = field(default_factory=list)
    active_agent: str | None = None
    pending: dict[str, Any] | None = None
    meta: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "session_id": self.session_id,
            "messages": [m.to_dict() for m in self.messages],
            "active_agent": self.active_agent,
            "pending": self.pending,
            "meta": self.meta,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SessionState:
        return cls(
            session_id=str(data.get("session_id", "")),
            messages=[Msg.from_dict(m) for m in data.get("messages") or []],
            active_agent=data.get("active_agent"),
            pending=data.get("pending"),
            meta=dict(data.get("meta") or {}),
        )


class SessionManager:
    """In-process cache in front of a persistent SessionRepository (duck-typed)."""

    def __init__(self, repo: Any | None = None, max_messages: int = 40) -> None:
        self.repo = repo
        self.max_messages = max_messages
        self._cache: dict[str, SessionState] = {}

    async def get(self, session_id: str) -> SessionState:
        if session_id in self._cache:
            return self._cache[session_id]
        state: SessionState | None = None
        if self.repo is not None:
            raw = await self.repo.load(session_id, "state")
            if raw:
                state = SessionState.from_dict(raw)
                if not state.session_id:
                    state.session_id = session_id
        state = state or SessionState(session_id=session_id)
        self._cache[session_id] = state
        return state

    async def append_messages(self, session_id: str, messages: list[Msg]) -> SessionState:
        state = await self.get(session_id)
        state.messages = trim_history([*state.messages, *messages], self.max_messages)
        await self.save(state)
        return state

    async def save(self, state: SessionState) -> None:
        self._cache[state.session_id] = state
        if self.repo is not None:
            await self.repo.save(state.session_id, "state", state.to_dict())

    async def clear(self, session_id: str) -> None:
        self._cache.pop(session_id, None)
        if self.repo is not None:
            await self.repo.delete(session_id)
