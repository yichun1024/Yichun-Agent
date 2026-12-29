"""Typed per-session event bus mapped directly onto SSE frames."""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Any

from gogo_travel.domain.enums import EventType

EVENT_TYPES: tuple[str, ...] = tuple(e.value for e in EventType)


@dataclass
class Event:
    type: str
    session_id: str
    data: dict[str, Any] = field(default_factory=dict)
    seq: int = 0
    ts: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        return {"type": self.type, "session_id": self.session_id, "data": self.data, "seq": self.seq, "ts": self.ts}

    def to_sse(self) -> str:
        payload = json.dumps(self.to_dict(), ensure_ascii=False, default=str)
        return f"id: {self.seq}\nevent: {self.type}\ndata: {payload}\n\n"


class EventBus:
    def __init__(self, max_queue_size: int = 200) -> None:
        self._subscribers: dict[str, list[asyncio.Queue[Event]]] = {}
        self._seq: dict[str, int] = {}
        self._max_queue_size = max_queue_size

    def subscribe(self, session_id: str) -> asyncio.Queue[Event]:
        queue: asyncio.Queue[Event] = asyncio.Queue(maxsize=self._max_queue_size)
        self._subscribers.setdefault(session_id, []).append(queue)
        return queue

    def unsubscribe(self, session_id: str, queue: asyncio.Queue[Event]) -> None:
        queues = self._subscribers.get(session_id)
        if not queues:
            return
        if queue in queues:
            queues.remove(queue)
        if not queues:
            self._subscribers.pop(session_id, None)

    @asynccontextmanager
    async def subscribe_ctx(self, session_id: str) -> AsyncIterator[asyncio.Queue[Event]]:
        queue = self.subscribe(session_id)
        try:
            yield queue
        finally:
            self.unsubscribe(session_id, queue)

    def subscriber_count(self, session_id: str) -> int:
        return len(self._subscribers.get(session_id, []))

    async def publish(self, event_type: EventType | str, session_id: str, data: dict[str, Any] | None = None) -> Event:
        seq = self._seq.get(session_id, 0) + 1
        self._seq[session_id] = seq
        event = Event(
            type=str(event_type.value if isinstance(event_type, EventType) else event_type),
            session_id=session_id,
            data=data or {},
            seq=seq,
        )
        for queue in list(self._subscribers.get(session_id, [])):
            try:
                queue.put_nowait(event)
            except asyncio.QueueFull:
                # drop oldest to make room for the latest event
                try:
                    queue.get_nowait()
                    queue.put_nowait(event)
                except (asyncio.QueueEmpty, asyncio.QueueFull):
                    pass
        return event

    def reset(self) -> None:
        self._subscribers.clear()
        self._seq.clear()
