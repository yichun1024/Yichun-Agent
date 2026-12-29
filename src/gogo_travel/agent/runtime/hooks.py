"""Lifecycle hooks for the agent runtime."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Any

from gogo_travel.agent.runtime.message import Msg
from gogo_travel.agent.runtime.toolkit import ToolResult
from gogo_travel.core.logging import get_logger
from gogo_travel.domain.ports import LLMResponse

logger = get_logger(__name__)


@dataclass
class HookContext:
    session_id: str
    user_id: str
    agent_name: str
    request_id: str = ""
    state: dict[str, Any] = field(default_factory=dict)
    cancel_event: asyncio.Event = field(default_factory=asyncio.Event)
    plan: Any = None

    @property
    def cancelled(self) -> bool:
        return self.cancel_event.is_set()


class Hook:
    """Base hook with no-op defaults; subclasses override what they need."""

    async def on_start(self, ctx: HookContext) -> None: ...

    async def before_llm(self, ctx: HookContext, messages: list[Msg]) -> list[Msg]:
        return messages

    async def after_llm(self, ctx: HookContext, response: LLMResponse) -> None: ...

    async def before_tool(self, ctx: HookContext, name: str, arguments: dict[str, Any]) -> None: ...

    async def after_tool(self, ctx: HookContext, name: str, result: ToolResult) -> None: ...

    async def on_finish(self, ctx: HookContext, text: str) -> None: ...

    async def on_error(self, ctx: HookContext, error: Exception) -> None: ...


class HookChain:
    def __init__(self, hooks: list[Hook] | None = None) -> None:
        self.hooks: list[Hook] = list(hooks or [])

    def add(self, hook: Hook) -> None:
        self.hooks.append(hook)

    async def _safe(self, coro: Any, hook_name: str) -> None:
        try:
            await coro
        except Exception as exc:  # noqa: BLE001
            logger.warning("hook_failed", hook=hook_name, error=str(exc))

    async def on_start(self, ctx: HookContext) -> None:
        for hook in self.hooks:
            await self._safe(hook.on_start(ctx), type(hook).__name__)

    async def before_llm(self, ctx: HookContext, messages: list[Msg]) -> list[Msg]:
        current = messages
        for hook in self.hooks:
            try:
                result = await hook.before_llm(ctx, current)
                if result is not None:
                    current = result
            except Exception as exc:  # noqa: BLE001
                logger.warning("hook_failed", hook=type(hook).__name__, error=str(exc))
        return current

    async def after_llm(self, ctx: HookContext, response: LLMResponse) -> None:
        for hook in self.hooks:
            await self._safe(hook.after_llm(ctx, response), type(hook).__name__)

    async def before_tool(self, ctx: HookContext, name: str, arguments: dict[str, Any]) -> None:
        for hook in self.hooks:
            await self._safe(hook.before_tool(ctx, name, arguments), type(hook).__name__)

    async def after_tool(self, ctx: HookContext, name: str, result: ToolResult) -> None:
        for hook in self.hooks:
            await self._safe(hook.after_tool(ctx, name, result), type(hook).__name__)

    async def on_finish(self, ctx: HookContext, text: str) -> None:
        for hook in self.hooks:
            await self._safe(hook.on_finish(ctx, text), type(hook).__name__)

    async def on_error(self, ctx: HookContext, error: Exception) -> None:
        for hook in self.hooks:
            await self._safe(hook.on_error(ctx, error), type(hook).__name__)
