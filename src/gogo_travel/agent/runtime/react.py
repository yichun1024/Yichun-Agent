"""Bounded ReAct loop with tool calling, cancellation and HITL suspend support."""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from typing import Any

from gogo_travel.agent.runtime.events import EventBus
from gogo_travel.agent.runtime.hooks import HookChain, HookContext
from gogo_travel.agent.runtime.message import Msg
from gogo_travel.agent.runtime.toolkit import Toolkit
from gogo_travel.core.logging import get_logger
from gogo_travel.domain.enums import EventType
from gogo_travel.domain.ports import LLMClient

logger = get_logger(__name__)


@dataclass
class AgentResult:
    text: str = ""
    messages: list[Msg] = field(default_factory=list)
    iterations: int = 0
    suspended: bool = False
    interrupted: bool = False
    tool_calls: list[str] = field(default_factory=list)


class ReActAgent:
    def __init__(
        self,
        *,
        name: str,
        system_prompt: str,
        llm: LLMClient,
        toolkit: Toolkit | None = None,
        hooks: HookChain | None = None,
        max_iterations: int = 6,
        bus: EventBus | None = None,
        session_id: str = "",
        user_id: str = "",
        model: str | None = None,
    ) -> None:
        self.name = name
        self.system_prompt = system_prompt
        self.llm = llm
        self.toolkit = toolkit or Toolkit()
        self.hooks = hooks or HookChain()
        self.max_iterations = max_iterations
        self.bus = bus
        self.session_id = session_id
        self.user_id = user_id
        self.model = model

    async def _emit(self, event_type: EventType, data: dict[str, Any]) -> None:
        if self.bus is not None and self.session_id:
            await self.bus.publish(event_type, self.session_id, data)

    async def run(
        self,
        user_input: str,
        *,
        history: list[Msg] | None = None,
        ctx: HookContext | None = None,
        emit_message: bool = True,
    ) -> AgentResult:
        ctx = ctx or HookContext(session_id=self.session_id, user_id=self.user_id, agent_name=self.name)
        await self.hooks.on_start(ctx)
        messages: list[Msg] = [Msg("system", self.system_prompt), *list(history or []), Msg("user", user_input)]
        tool_calls_used: list[str] = []

        try:
            for iteration in range(1, self.max_iterations + 1):
                if ctx.cancelled:
                    logger.info("react_interrupted", agent=self.name, iteration=iteration)
                    return AgentResult(
                        messages=messages, iterations=iteration - 1, interrupted=True, tool_calls=tool_calls_used
                    )

                messages = await self.hooks.before_llm(ctx, messages)
                await self._emit(EventType.THINKING, {"agent": self.name, "iteration": iteration})
                response = await self.llm.complete(
                    [m.to_openai() for m in messages],
                    tools=self.toolkit.schemas() or None,
                    model=self.model,
                )
                await self.hooks.after_llm(ctx, response)

                if not response.tool_calls:
                    text = response.content.strip() or "（无回复内容）"
                    messages.append(Msg("assistant", text))
                    if emit_message:
                        await self._emit(EventType.MESSAGE, {"content": text, "agent": self.name})
                    await self.hooks.on_finish(ctx, text)
                    return AgentResult(text=text, messages=messages, iterations=iteration, tool_calls=tool_calls_used)

                messages.append(Msg("assistant", response.content, tool_calls=response.tool_calls))
                for call in response.tool_calls:
                    if ctx.cancelled:
                        return AgentResult(
                            messages=messages, iterations=iteration, interrupted=True, tool_calls=tool_calls_used
                        )
                    await self.hooks.before_tool(ctx, call.name, call.arguments)
                    await self._emit(EventType.PROGRESS, {"agent": self.name, "step": call.name, "status": "running"})
                    tool_started = time.perf_counter()
                    result = await self.toolkit.execute(call.name, call.arguments, ctx)  # type: ignore[arg-type]
                    tool_elapsed = round((time.perf_counter() - tool_started) * 1000, 2)
                    tool_calls_used.append(call.name)
                    await self.hooks.after_tool(ctx, call.name, result)
                    progress: dict[str, Any] = {
                        "agent": self.name,
                        "step": call.name,
                        "status": "done" if result.ok else "failed",
                        "elapsed_ms": tool_elapsed,
                    }
                    if not result.ok and result.error:
                        progress["error"] = result.error
                    await self._emit(EventType.PROGRESS, progress)
                    messages.append(Msg("tool", result.content, tool_call_id=call.id, name=call.name))

                if ctx.state.get("suspend"):
                    await self.hooks.on_finish(ctx, "")
                    return AgentResult(
                        messages=messages, iterations=iteration, suspended=True, tool_calls=tool_calls_used
                    )

            fallback = "已达到最大推理轮次，请补充更明确的信息后重试。"
            messages.append(Msg("assistant", fallback))
            if emit_message:
                await self._emit(EventType.MESSAGE, {"content": fallback, "agent": self.name})
            await self.hooks.on_finish(ctx, fallback)
            return AgentResult(
                text=fallback, messages=messages, iterations=self.max_iterations, tool_calls=tool_calls_used
            )
        except asyncio.CancelledError:
            logger.info("react_cancelled", agent=self.name)
            raise
        except Exception as exc:
            await self.hooks.on_error(ctx, exc)
            raise
