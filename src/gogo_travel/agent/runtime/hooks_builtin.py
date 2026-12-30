"""Built-in hooks: progress events, token accounting and dynamic time injection."""

from __future__ import annotations

import time
from datetime import datetime
from typing import Any

from gogo_travel.agent.runtime.events import EventBus
from gogo_travel.agent.runtime.hooks import Hook, HookContext
from gogo_travel.agent.runtime.message import Msg
from gogo_travel.core.logging import get_logger
from gogo_travel.domain.enums import EventType
from gogo_travel.domain.ports import LLMResponse

logger = get_logger(__name__)


class ProgressNotifierHook(Hook):
    def __init__(self, bus: EventBus) -> None:
        self.bus = bus

    async def on_start(self, ctx: HookContext) -> None:
        if ctx.session_id:
            await self.bus.publish(EventType.AGENT_SWITCH, ctx.session_id, {"agent": ctx.agent_name})
            await self.bus.publish(EventType.PROGRESS, ctx.session_id, {"agent": ctx.agent_name, "status": "started"})

    async def on_finish(self, ctx: HookContext, text: str) -> None:
        if ctx.session_id:
            await self.bus.publish(EventType.PROGRESS, ctx.session_id, {"agent": ctx.agent_name, "status": "finished"})


class TokenUsageHook(Hook):
    def __init__(self, metrics: Any | None = None) -> None:
        self.metrics = metrics

    async def after_llm(self, ctx: HookContext, response: LLMResponse) -> None:
        usage = ctx.state.setdefault("usage", {"prompt_tokens": 0, "completion_tokens": 0, "calls": 0})
        usage["prompt_tokens"] += response.prompt_tokens
        usage["completion_tokens"] += response.completion_tokens
        usage["calls"] += 1
        if self.metrics is not None:
            self.metrics.inc_llm_tokens(response.prompt_tokens, response.completion_tokens, response.model)


class DynamicTimeInjectionHook(Hook):
    """Insert current time as a trailing system message, keeping the main prompt prefix stable."""

    async def before_llm(self, ctx: HookContext, messages: list[Msg]) -> list[Msg]:
        stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
        note = Msg("system", f"当前时间：{stamp}", meta={"injected": "time"})
        cleaned = [m for m in messages if m.meta.get("injected") != "time"]
        if cleaned and cleaned[0].role == "system":
            return [cleaned[0], note, *cleaned[1:]]
        return [note, *cleaned]


class ExecutionLoggerHook(Hook):
    """Records execution timing in session state and emits one structured log per run."""

    async def on_start(self, ctx: HookContext) -> None:
        ctx.state["started_at"] = time.time()

    @staticmethod
    def _elapsed_ms(ctx: HookContext) -> float | None:
        started = ctx.state.get("started_at")
        if isinstance(started, (int, float)):
            return round((time.time() - started) * 1000, 2)
        return None

    async def on_finish(self, ctx: HookContext, text: str) -> None:
        elapsed_ms = self._elapsed_ms(ctx)
        if elapsed_ms is not None:
            ctx.state["elapsed_ms"] = elapsed_ms
        logger.info(
            "agent_executed",
            agent=ctx.agent_name,
            session_id=ctx.session_id,
            elapsed_ms=elapsed_ms,
            usage=ctx.state.get("usage"),
            reply_chars=len(text or ""),
        )

    async def on_error(self, ctx: HookContext, error: Exception) -> None:
        logger.warning(
            "agent_failed",
            agent=ctx.agent_name,
            session_id=ctx.session_id,
            elapsed_ms=self._elapsed_ms(ctx),
            error=str(error),
        )
