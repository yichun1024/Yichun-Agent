"""Agent and execution registries: per-session instances and graceful interrupt."""

from __future__ import annotations

import asyncio
from collections.abc import Callable

from gogo_travel.agent.runtime.react import ReActAgent


class AgentRegistry:
    def __init__(self) -> None:
        self._factories: dict[str, Callable[[], ReActAgent]] = {}

    def register(self, name: str, factory: Callable[[], ReActAgent]) -> None:
        self._factories[name] = factory

    def names(self) -> list[str]:
        return sorted(self._factories.keys())

    def has(self, name: str) -> bool:
        return name in self._factories

    def create(self, name: str) -> ReActAgent:
        factory = self._factories.get(name)
        if factory is None:
            raise KeyError(f"agent not registered: {name}")
        return factory()


class ExecutionRegistry:
    """Tracks running agent executions so an interrupt request can cancel them."""

    def __init__(self) -> None:
        self._events: dict[str, asyncio.Event] = {}
        self._tasks: dict[str, asyncio.Task[object]] = {}

    def register(self, session_id: str, *, task: asyncio.Task[object] | None = None) -> asyncio.Event:
        event = asyncio.Event()
        self._events[session_id] = event
        if task is not None:
            self._tasks[session_id] = task
        return event

    def unregister(self, session_id: str) -> None:
        self._events.pop(session_id, None)
        self._tasks.pop(session_id, None)

    def is_running(self, session_id: str) -> bool:
        event = self._events.get(session_id)
        return event is not None and not event.is_set()

    def cancel_event(self, session_id: str) -> asyncio.Event | None:
        return self._events.get(session_id)

    async def interrupt(self, session_id: str) -> bool:
        event = self._events.get(session_id)
        if event is None:
            return False
        event.set()
        task = self._tasks.get(session_id)
        if task is not None and not task.done():
            task.cancel()
        return True
