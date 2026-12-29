"""Unit tests for the agent runtime: toolkit, ReAct loop, hooks, events, sessions, plan, registry."""

from __future__ import annotations

import asyncio

from gogo_travel.agent.runtime.events import EventBus
from gogo_travel.agent.runtime.hooks import HookChain, HookContext
from gogo_travel.agent.runtime.hooks_builtin import DynamicTimeInjectionHook, TokenUsageHook
from gogo_travel.agent.runtime.message import Msg, trim_history
from gogo_travel.agent.runtime.plan import PlanNotebook, PlanStatus
from gogo_travel.agent.runtime.react import ReActAgent
from gogo_travel.agent.runtime.registry import AgentRegistry, ExecutionRegistry
from gogo_travel.agent.runtime.session import SessionManager, SessionState
from gogo_travel.agent.runtime.toolkit import ToolContext, Toolkit
from gogo_travel.domain.enums import EventType
from gogo_travel.domain.ports import LLMResponse
from tests.fakes import BrokenHook, MemorySessionRepo, RecordingHook, ScriptedLLM, tool_call


async def test_toolkit_validation_and_execution() -> None:
    toolkit = Toolkit()

    async def add(ctx: ToolContext, a: int, b: int = 1) -> dict:
        return {"sum": a + b, "user": ctx.user_id}

    toolkit.add(
        "add",
        "add two numbers",
        add,
        properties={"a": {"type": "integer"}, "b": {"type": "integer"}},
        required=["a"],
    )
    assert toolkit.has("add") and toolkit.names() == ["add"]
    assert toolkit.schemas()[0]["function"]["name"] == "add"

    ctx = ToolContext(session_id="s1", user_id="u1", agent_name="test")
    ok = await toolkit.execute("add", {"a": 2, "b": 3}, ctx)
    assert ok.ok is True and '"sum": 5' in ok.content

    missing = await toolkit.execute("add", {"b": 3}, ctx)
    assert missing.ok is False and "缺少必填参数" in (missing.error or "")

    unknown_arg = await toolkit.execute("add", {"a": 1, "zzz": 1}, ctx)
    assert unknown_arg.ok is False and "不支持的参数" in (unknown_arg.error or "")

    assert (await toolkit.execute("nope", {}, ctx)).error == "未知工具: nope"

    async def boom(ctx: ToolContext) -> None:
        raise RuntimeError("explode")

    toolkit.add("boom", "fails", boom)
    failed = await toolkit.execute("boom", {}, ctx)
    assert failed.ok is False and "explode" in (failed.error or "")

    import pytest

    with pytest.raises(ValueError):
        toolkit.add("add", "dup", add)


async def test_react_direct_answer_emits_events() -> None:
    bus = EventBus()
    queue = bus.subscribe("s1")
    llm = ScriptedLLM([LLMResponse(content="你好，我是差旅助手", prompt_tokens=10, completion_tokens=5)])
    agent = ReActAgent(name="master", system_prompt="sys", llm=llm, bus=bus, session_id="s1")

    result = await agent.run("你好")

    assert result.text == "你好，我是差旅助手"
    assert result.iterations == 1
    assert result.messages[-1].role == "assistant"
    assert llm.calls[0]["messages"][0] == {"role": "system", "content": "sys"}
    events = []
    while not queue.empty():
        events.append(queue.get_nowait())
    types = [e.type for e in events]
    assert EventType.THINKING.value in types
    assert EventType.MESSAGE.value in types


async def test_react_tool_call_then_answer() -> None:
    bus = EventBus()
    toolkit = Toolkit()

    async def get_time(ctx: ToolContext) -> str:
        return "2026-12-29 19:00"

    toolkit.add("get_time", "get current time", get_time)
    llm = ScriptedLLM(
        [
            tool_call("call_1", "get_time"),
            LLMResponse(content="现在是 19:00"),
        ]
    )
    log: list[str] = []
    agent = ReActAgent(
        name="time-agent",
        system_prompt="sys",
        llm=llm,
        toolkit=toolkit,
        hooks=HookChain([RecordingHook(log)]),
        bus=bus,
        session_id="s1",
    )
    result = await agent.run("现在几点")

    assert result.text == "现在是 19:00"
    assert result.iterations == 2
    assert result.tool_calls == ["get_time"]
    tool_messages = [m for m in result.messages if m.role == "tool"]
    assert tool_messages and "2026-12-29 19:00" in tool_messages[0].content
    # second LLM call sees the tool result and tool schemas
    second_messages = llm.calls[1]["messages"]
    assert second_messages[-1]["role"] == "tool"
    assert llm.calls[0]["tools"][0]["function"]["name"] == "get_time"
    assert log == [
        "hook:start",
        "hook:before_llm",
        "hook:after_llm",
        "hook:before_tool:get_time",
        "hook:after_tool:get_time",
        "hook:before_llm",
        "hook:after_llm",
        "hook:finish",
    ]


async def test_react_max_iterations_and_broken_hook_tolerance() -> None:
    toolkit = Toolkit()
    toolkit.add("ping", "ping", lambda ctx: "pong")  # type: ignore[arg-type]
    llm = ScriptedLLM([tool_call(f"c{i}", "ping") for i in range(3)])
    agent = ReActAgent(
        name="looper",
        system_prompt="sys",
        llm=llm,
        toolkit=toolkit,
        hooks=HookChain([BrokenHook()]),
        max_iterations=3,
    )
    result = await agent.run("loop")
    assert result.iterations == 3
    assert "最大推理轮次" in result.text


async def test_react_cancellation_and_suspend() -> None:
    toolkit = Toolkit()

    async def ask(ctx: ToolContext) -> str:
        ctx.state["suspend"] = True
        ctx.state["pending"] = {"question": "去哪里？"}
        return "等待用户输入"

    toolkit.add("ask_user", "ask user", ask)
    llm = ScriptedLLM([tool_call("c1", "ask_user")])
    agent = ReActAgent(name="hitl", system_prompt="sys", llm=llm, toolkit=toolkit)
    result = await agent.run("帮我订票")
    assert result.suspended is True
    assert len(llm.calls) == 1  # loop stopped right after suspension

    ctx = HookContext(session_id="s2", user_id="u1", agent_name="x")
    ctx.cancel_event.set()
    llm2 = ScriptedLLM([LLMResponse(content="should not be called")])
    agent2 = ReActAgent(name="cancel", system_prompt="sys", llm=llm2)
    cancelled = await agent2.run("hi", ctx=ctx)
    assert cancelled.interrupted is True
    assert llm2.calls == []


async def test_token_usage_and_dynamic_time_hooks() -> None:
    llm = ScriptedLLM([LLMResponse(content="ok", prompt_tokens=7, completion_tokens=3, model="qwen-plus")])
    ctx = HookContext(session_id="s1", user_id="u1", agent_name="a")
    agent = ReActAgent(
        name="a",
        system_prompt="sys",
        llm=llm,
        hooks=HookChain([TokenUsageHook(), DynamicTimeInjectionHook()]),
    )
    await agent.run("hello", ctx=ctx)
    assert ctx.state["usage"] == {"prompt_tokens": 7, "completion_tokens": 3, "calls": 1}
    sent = llm.calls[0]["messages"]
    assert sent[0]["content"] == "sys"
    assert "当前时间" in sent[1]["content"]
    assert sent[1]["role"] == "system"
    # second run with injected time message in history keeps prefix stable
    ctx2 = HookContext(session_id="s1", user_id="u1", agent_name="a")
    ctx2.state["messages"] = [Msg("system", "sys"), Msg("system", "当前时间：old", meta={"injected": "time"})]
    llm2 = ScriptedLLM([LLMResponse(content="ok")])
    agent2 = ReActAgent(name="a", system_prompt="sys", llm=llm2, hooks=HookChain([DynamicTimeInjectionHook()]))
    await agent2.run("again", ctx=ctx2)
    assert llm2.calls[0]["messages"][0]["content"] == "sys"
    assert sum(1 for m in llm2.calls[0]["messages"] if "当前时间" in m["content"]) == 1


async def test_event_bus_subscribe_unsubscribe_and_sse() -> None:
    bus = EventBus(max_queue_size=2)
    queue = bus.subscribe("s1")
    assert bus.subscriber_count("s1") == 1
    e1 = await bus.publish(EventType.MESSAGE, "s1", {"content": "a"})
    assert e1.seq == 1
    await bus.publish(EventType.MESSAGE, "s1", {"content": "b"})
    await bus.publish(EventType.DONE, "s1", {})  # queue full -> drops oldest
    first = queue.get_nowait()
    second = queue.get_nowait()
    assert first.seq == 2 and second.type == EventType.DONE.value
    sse = second.to_sse()
    assert "event: done" in sse and "data: {" in sse
    bus.unsubscribe("s1", queue)
    assert bus.subscriber_count("s1") == 0


async def test_session_manager_persists_and_trims() -> None:
    repo = MemorySessionRepo()
    manager = SessionManager(repo=repo, max_messages=4)
    state = await manager.get("s1")
    assert state.messages == []
    await manager.append_messages("s1", [Msg("user", "1"), Msg("assistant", "2"), Msg("user", "3")])
    await manager.save(state)
    assert repo.data[("s1", "state")]["messages"][0]["content"] == "1"

    restored = SessionManager(repo=repo, max_messages=4)
    loaded = await restored.get("s1")
    assert [m.content for m in loaded.messages] == ["1", "2", "3"]

    await restored.append_messages("s1", [Msg("user", "4"), Msg("assistant", "5")])
    assert len(loaded.messages) <= 4
    assert loaded.messages[0].role == "user"

    trimmed = trim_history(
        [
            Msg("user", "u1"),
            Msg("assistant", "", tool_calls=[]),
            Msg("tool", "r1"),
            Msg("user", "u2"),
            Msg("assistant", "a2"),
        ],
        max_messages=4,
    )
    assert trimmed[0].role == "tool" or trimmed[0].role == "user"

    await restored.clear("s1")
    assert await restored.get("s1") != loaded
    roundtrip = SessionState.from_dict(loaded.to_dict())
    assert roundtrip.session_id == "s1"


async def test_plan_notebook_publishes_updates() -> None:
    bus = EventBus()
    queue = bus.subscribe("s1")
    plan = PlanNotebook(session_id="s1", bus=bus)
    t1 = plan.add("查询差旅单")
    t2 = plan.add("规划行程")
    await plan.update(t1.id, PlanStatus.DONE)
    event = queue.get_nowait()
    assert event.type == EventType.PLAN_UPDATE.value
    assert event.data["tasks"][0]["status"] == "done"
    assert plan.completed is False
    await plan.update(t2.id, PlanStatus.DONE)
    assert plan.completed is True
    assert plan.find("missing") is None


async def test_agent_and_execution_registries() -> None:
    registry = AgentRegistry()
    registry.register("master", lambda: ReActAgent(name="master", system_prompt="s", llm=ScriptedLLM()))
    assert registry.names() == ["master"] and registry.has("master")
    assert registry.create("master").name == "master"

    import pytest

    with pytest.raises(KeyError):
        registry.create("missing")

    executions = ExecutionRegistry()
    event = executions.register("s1")
    assert executions.is_running("s1") is True
    assert await executions.interrupt("s1") is True
    assert event.is_set() and executions.is_running("s1") is False
    assert await executions.interrupt("s-unknown") is False
    executions.unregister("s1")
    assert executions.cancel_event("s1") is None


def test_msg_serialization_and_event_loop_sanity() -> None:
    msg = Msg("assistant", "", tool_calls=[])
    data = msg.to_dict()
    restored = Msg.from_dict(data)
    assert restored.role == "assistant"
    assert msg.to_openai()["role"] == "assistant"
    assert asyncio.get_event_loop_policy() is not None
