"""Agent and execution registries: per-session instances and graceful interrupt."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from functools import partial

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
            task.add_done_callback(partial(self._on_task_done, session_id))
        return event

    def _on_task_done(self, session_id: str, task: asyncio.Task[object]) -> None:
        if self._tasks.get(session_id) is task:
            self.unregister(session_id)

    def unregister(self, session_id: str) -> None:
        self._events.pop(session_id, None)
        self._tasks.pop(session_id, None)

    def is_running(self, session_id: str) -> bool:
        event = self._events.get(session_id)
        return event is not None and not event.is_set()

    def has_active(self, session_id: str) -> bool:
        """True while a registered task is still executing and has not been interrupted."""
        task = self._tasks.get(session_id)
        if task is not None:
            return not task.done()
        event = self._events.get(session_id)
        return event is not None and not event.is_set()

    def task_of(self, session_id: str) -> asyncio.Task[object] | None:
        return self._tasks.get(session_id)

    def count(self) -> int:
        return len(self._events)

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

    async def shutdown(self) -> None:
        """Signal and cancel every in-flight execution during application shutdown."""
        for event in list(self._events.values()):
            event.set()
        tasks = [task for task in self._tasks.values() if not task.done()]
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self._events.clear()
        self._tasks.clear()
