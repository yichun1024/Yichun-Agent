"""Typed per-session event bus mapped directly onto SSE frames, with replay history."""

from __future__ import annotations

import asyncio
import json
import time
from collections import OrderedDict, deque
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
    def __init__(self, max_queue_size: int = 200, max_history: int = 500, max_sessions: int = 500) -> None:
        self._subscribers: dict[str, list[asyncio.Queue[Event]]] = {}
        self._seq: dict[str, int] = {}
        self._history: OrderedDict[str, deque[Event]] = OrderedDict()
        self._max_queue_size = max_queue_size
        self._max_history = max(1, max_history)
        self._max_sessions = max(1, max_sessions)

    def subscribe(self, session_id: str, after_seq: int | None = None) -> asyncio.Queue[Event]:
        """Create a live subscription. When ``after_seq`` is given, buffered events with seq > after_seq are preloaded."""
        queue: asyncio.Queue[Event] = asyncio.Queue(maxsize=self._max_queue_size)
        if after_seq is not None:
            for event in self.replay(session_id, after_seq):
                try:
                    queue.put_nowait(event)
                except asyncio.QueueFull:
                    try:
                        queue.get_nowait()
                        queue.put_nowait(event)
                    except (asyncio.QueueEmpty, asyncio.QueueFull):
                        break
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
    async def subscribe_ctx(self, session_id: str, after_seq: int | None = None) -> AsyncIterator[asyncio.Queue[Event]]:
        queue = self.subscribe(session_id, after_seq=after_seq)
        try:
            yield queue
        finally:
            self.unsubscribe(session_id, queue)

    def subscriber_count(self, session_id: str) -> int:
        return len(self._subscribers.get(session_id, []))

    def _remember(self, event: Event) -> None:
        history = self._history.get(event.session_id)
        if history is None:
            history = deque(maxlen=self._max_history)
            self._history[event.session_id] = history
        else:
            self._history.move_to_end(event.session_id)
        history.append(event)
        while len(self._history) > self._max_sessions:
            self._history.popitem(last=False)

    def replay(self, session_id: str, after_seq: int = 0) -> list[Event]:
        """Return buffered events with seq > after_seq in publication order."""
        return [event for event in self._history.get(session_id, ()) if event.seq > after_seq]

    def history(self, session_id: str) -> list[Event]:
        return list(self._history.get(session_id, ()))

    def clear_history(self, session_id: str) -> None:
        self._history.pop(session_id, None)

    async def publish(self, event_type: EventType | str, session_id: str, data: dict[str, Any] | None = None) -> Event:
        seq = self._seq.get(session_id, 0) + 1
        self._seq[session_id] = seq
        event = Event(
            type=str(event_type.value if isinstance(event_type, EventType) else event_type),
            session_id=session_id,
            data=data or {},
            seq=seq,
        )
        self._remember(event)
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
        self._history.clear()
