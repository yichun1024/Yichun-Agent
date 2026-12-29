"""Test doubles for LLM, tools and hooks."""

from __future__ import annotations

from typing import Any

from gogo_travel.agent.runtime.hooks import Hook, HookContext
from gogo_travel.agent.runtime.message import Msg
from gogo_travel.domain.ports import LLMResponse, ToolCall
from gogo_travel.infrastructure.llm import HashEmbedder


class ScriptedLLM:
    """Returns scripted LLMResponse objects in order and records every call."""

    def __init__(self, responses: list[LLMResponse] | None = None) -> None:
        self.responses: list[LLMResponse] = list(responses or [])
        self.calls: list[dict[str, Any]] = []
        self.embedded: list[list[str]] = []
        self.embedder = HashEmbedder(dim=64)

    async def complete(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]] | None = None,
        model: str | None = None,
        temperature: float = 0.2,
    ) -> LLMResponse:
        self.calls.append({"messages": messages, "tools": tools, "model": model})
        if not self.responses:
            raise AssertionError("ScriptedLLM: no scripted response left")
        return self.responses.pop(0)

    async def stream(self, messages: list[dict[str, Any]], *, model: str | None = None, temperature: float = 0.2):
        if not self.responses:
            raise AssertionError("ScriptedLLM: no scripted response left")
        response = self.responses.pop(0)
        for ch in response.content:
            yield ch

    async def embed(self, texts: list[str]) -> list[list[float]]:
        self.embedded.append(texts)
        return await self.embedder.embed(texts)


def tool_call(call_id: str, name: str, arguments: dict[str, Any] | None = None) -> LLMResponse:
    return LLMResponse(content="", tool_calls=[ToolCall(id=call_id, name=name, arguments=arguments or {})])


class RecordingHook(Hook):
    def __init__(self, log: list[str], tag: str = "hook") -> None:
        self.log = log
        self.tag = tag

    async def on_start(self, ctx: HookContext) -> None:
        self.log.append(f"{self.tag}:start")

    async def before_llm(self, ctx: HookContext, messages: list[Msg]) -> list[Msg]:
        self.log.append(f"{self.tag}:before_llm")
        return messages

    async def after_llm(self, ctx: HookContext, response: LLMResponse) -> None:
        self.log.append(f"{self.tag}:after_llm")

    async def before_tool(self, ctx: HookContext, name: str, arguments: dict[str, Any]) -> None:
        self.log.append(f"{self.tag}:before_tool:{name}")

    async def after_tool(self, ctx: HookContext, name: str, result: Any) -> None:
        self.log.append(f"{self.tag}:after_tool:{name}")

    async def on_finish(self, ctx: HookContext, text: str) -> None:
        self.log.append(f"{self.tag}:finish")

    async def on_error(self, ctx: HookContext, error: Exception) -> None:
        self.log.append(f"{self.tag}:error")


class BrokenHook(Hook):
    async def on_start(self, ctx: HookContext) -> None:
        raise RuntimeError("hook boom")

    async def after_llm(self, ctx: HookContext, response: LLMResponse) -> None:
        raise RuntimeError("hook boom")


class MemorySessionRepo:
    def __init__(self) -> None:
        self.data: dict[tuple[str, str], dict[str, Any]] = {}

    async def load(self, session_id: str, state_key: str = "state") -> dict[str, Any] | None:
        return self.data.get((session_id, state_key))

    async def save(self, session_id: str, state_key: str, state: dict[str, Any]) -> None:
        self.data[(session_id, state_key)] = state

    async def delete(self, session_id: str) -> None:
        for key in [k for k in self.data if k[0] == session_id]:
            self.data.pop(key, None)
