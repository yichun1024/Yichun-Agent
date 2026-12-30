"""Tests for runtime wiring: tool circuit breaker, metrics, time injection and execution logging."""

from __future__ import annotations

from typing import Any

from gogo_travel.agent.runtime.events import EventBus
from gogo_travel.agent.runtime.hooks_builtin import (
    DynamicTimeInjectionHook,
    ExecutionLoggerHook,
    ProgressNotifierHook,
    TokenUsageHook,
)
from gogo_travel.agent.runtime.react import ReActAgent
from gogo_travel.agent.runtime.toolkit import ToolContext, Toolkit
from gogo_travel.agent.subagents.factory import AgentFactory
from gogo_travel.agent.tools.deps import ToolDeps
from gogo_travel.core.settings import Settings
from gogo_travel.domain.ports import LLMResponse
from gogo_travel.infrastructure.resilience import CircuitBreakerRegistry
from tests.fakes import ScriptedLLM, tool_call


class RecordingMetrics:
    def __init__(self) -> None:
        self.tool_calls: list[tuple[str, str]] = []
        self.tokens: list[tuple[int, int, str]] = []

    def inc_tool_call(self, tool: str, result: str) -> None:
        self.tool_calls.append((tool, result))

    def inc_llm_tokens(self, prompt_tokens: int, completion_tokens: int, model: str) -> None:
        self.tokens.append((prompt_tokens, completion_tokens, model))


async def test_toolkit_circuit_breaker_opens_blocks_and_recovers() -> None:
    now = [100.0]
    registry = CircuitBreakerRegistry(
        failure_threshold=2, cooldown_seconds=10, max_cooldown_seconds=40, clock=lambda: now[0]
    )
    metrics = RecordingMetrics()
    toolkit = Toolkit(breaker_registry=registry, monitored_tools={"flaky"}, metrics=metrics)
    state = {"fail": True, "calls": 0}

    async def flaky(ctx: ToolContext) -> str:
        state["calls"] += 1
        if state["fail"]:
            raise RuntimeError("upstream down")
        return "recovered"

    async def healthy(ctx: ToolContext) -> str:
        return "ok"

    toolkit.add("flaky", "unstable tool", flaky)
    toolkit.add("healthy", "stable tool", healthy)
    ctx = ToolContext(session_id="s1", user_id="u1")

    first = await toolkit.execute("flaky", {}, ctx)
    second = await toolkit.execute("flaky", {}, ctx)
    assert first.ok is False and second.ok is False
    assert registry.get("flaky").state.value == "OPEN"

    blocked = await toolkit.execute("flaky", {}, ctx)
    assert blocked.ok is False and "熔断" in (blocked.error or "")
    assert state["calls"] == 2  # handler not invoked while circuit is open

    # non-monitored tools keep working
    assert (await toolkit.execute("healthy", {}, ctx)).ok is True

    # cooldown elapsed -> half-open probe succeeds -> circuit closes
    now[0] += 11
    state["fail"] = False
    recovered = await toolkit.execute("flaky", {}, ctx)
    assert recovered.ok is True and recovered.content == "recovered"
    assert registry.get("flaky").state.value == "CLOSED"

    outcomes = [result for _, result in metrics.tool_calls]
    assert outcomes.count("error") == 2
    assert "blocked" in outcomes
    assert outcomes.count("ok") == 2
    assert toolkit.breaker_status()["flaky"] == "CLOSED"


async def test_toolkit_without_registry_counts_errors_without_blocking() -> None:
    metrics = RecordingMetrics()
    toolkit = Toolkit(metrics=metrics)

    async def boom(ctx: ToolContext) -> None:
        raise RuntimeError("explode")

    toolkit.add("boom", "fails", boom)
    ctx = ToolContext()
    for _ in range(3):
        result = await toolkit.execute("boom", {}, ctx)
        assert result.ok is False and "explode" in (result.error or "")
    assert toolkit.breaker_status() == {}
    assert [outcome for _, outcome in metrics.tool_calls] == ["error", "error", "error"]


async def test_react_progress_event_includes_elapsed_and_error() -> None:
    bus = EventBus()
    queue = bus.subscribe("s1")
    toolkit = Toolkit()

    async def fail_tool(ctx: ToolContext) -> None:
        raise RuntimeError("boom")

    toolkit.add("fail_tool", "always fails", fail_tool)
    llm = ScriptedLLM([tool_call("c1", "fail_tool"), LLMResponse(content="工具调用失败了")])
    agent = ReActAgent(name="a", system_prompt="sys", llm=llm, toolkit=toolkit, bus=bus, session_id="s1")

    await agent.run("go")

    events = []
    while not queue.empty():
        events.append(queue.get_nowait())
    failed = [e for e in events if e.type == "progress" and e.data.get("status") == "failed"]
    assert failed
    assert failed[0].data["step"] == "fail_tool"
    assert isinstance(failed[0].data["elapsed_ms"], float)
    assert "boom" in failed[0].data["error"]


async def test_factory_wires_hooks_metrics_and_breaker_registry() -> None:
    settings = Settings(
        _env_file=None,
        environment="test",
        tool_cb_enabled=True,
        tool_cb_failure_threshold=2,
        tool_cb_monitored=["query_weather"],
    )
    llm = ScriptedLLM([LLMResponse(content="上海住宿标准为 900 元/晚。", prompt_tokens=5, completion_tokens=3)])
    factory = AgentFactory(settings=settings, llm=llm, bus=EventBus())
    deps = ToolDeps(session=None, user_id="u1", settings=settings)  # type: ignore[arg-type]
    agent = factory.build("info", deps=deps, session_id="s-wire")

    hook_types = [type(hook) for hook in agent.hooks.hooks]
    assert ProgressNotifierHook in hook_types
    assert TokenUsageHook in hook_types
    assert DynamicTimeInjectionHook in hook_types
    assert ExecutionLoggerHook in hook_types
    assert agent.toolkit._breaker_registry is factory.breaker_registry
    assert factory.breaker_status() == {}

    result = await agent.run("上海住宿标准是多少")
    assert result.text.startswith("上海住宿标准")

    sent = llm.calls[0]["messages"]
    assert sent[0]["role"] == "system" and "差旅信息查询" in sent[0]["content"]
    assert any(m["role"] == "system" and "当前时间" in m["content"] for m in sent[1:])


def test_factory_disables_breaker_when_flag_off() -> None:
    settings = Settings(_env_file=None, environment="test", tool_cb_enabled=False)
    factory = AgentFactory(settings=settings, llm=ScriptedLLM(), bus=EventBus())
    deps = ToolDeps(session=None, user_id="u1", settings=settings)  # type: ignore[arg-type]
    agent = factory.build("info", deps=deps, session_id="s-off")
    assert agent.toolkit._breaker_registry is None
    assert factory.breaker_status() == {}


def test_runtime_metrics_adapter_delegates() -> None:
    from gogo_travel.observability.metrics import RuntimeMetrics

    metrics: Any = RuntimeMetrics()
    metrics.inc_tool_call("query_weather", "ok")
    metrics.inc_llm_tokens(1, 1, "qwen-plus")
