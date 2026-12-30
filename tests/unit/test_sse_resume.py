"""Tests for SSE event replay (Last-Event-ID), execution registry shutdown and bus history."""

from __future__ import annotations

import asyncio
import json

from gogo_travel.agent.bootstrap import build_pipeline
from gogo_travel.agent.runtime.events import EventBus
from gogo_travel.agent.runtime.registry import ExecutionRegistry
from gogo_travel.application.chat import ChatService
from gogo_travel.domain.enums import EventType
from gogo_travel.domain.ports import LLMResponse
from tests.conftest import login
from tests.fakes import ScriptedLLM


def _install_fake_llm(app, responses: list[LLMResponse]) -> ScriptedLLM:
    fake = ScriptedLLM(responses)
    settings = app.state.settings
    app.state.llm = fake
    app.state.pipeline = build_pipeline(settings, fake)
    app.state.chat_service = ChatService(
        db=app.state.db,
        settings=settings,
        llm=fake,
        pipeline=app.state.pipeline,
        bus=app.state.bus,
        storage=app.state.storage,
        executions=app.state.executions,
    )
    return fake


def _general_then_answer(text: str = "你好，我是差旅助手。") -> list[LLMResponse]:
    return [
        LLMResponse(content='{"intents":[{"intent":"general","confidence":"low","confidence_score":0.2}]}'),
        LLMResponse(content=text),
    ]


def _parse_events(body: str) -> list[dict]:
    return [json.loads(line.split(":", 1)[1].strip()) for line in body.splitlines() if line.startswith("data:")]


def _sse_post(client, headers, session_id: str, message: str, last_event_id: str | None = None) -> tuple[int, str]:
    extra = dict(headers)
    if last_event_id is not None:
        extra["Last-Event-ID"] = last_event_id
    with client.stream(
        "POST",
        f"/api/chat/{session_id}",
        headers=extra,
        json={"message": message, "stream": True},
    ) as resp:
        return resp.status_code, "".join(resp.iter_text())


async def test_event_bus_replay_history_and_lru() -> None:
    bus = EventBus(max_history=4, max_sessions=2)
    for i in range(5):
        await bus.publish(EventType.MESSAGE, "s1", {"i": i})
    assert [e.seq for e in bus.replay("s1", 2)] == [3, 4, 5]
    assert [e.seq for e in bus.replay("s1", 0)] == [2, 3, 4, 5]  # trimmed to max_history

    queue = bus.subscribe("s1", after_seq=4)
    assert queue.qsize() == 1
    assert queue.get_nowait().seq == 5
    live = bus.subscribe("s1")
    assert live.empty()

    await bus.publish(EventType.DONE, "s1", {})
    assert live.get_nowait().type == "done"
    assert queue.qsize() == 1

    bus.clear_history("s1")
    assert bus.replay("s1") == []
    assert [e.seq for e in bus.replay("s1")] == []

    other = EventBus(max_sessions=2)
    for sid in ("a", "b", "c"):
        await other.publish(EventType.MESSAGE, sid, {})
    assert other.replay("a") == []  # oldest session evicted
    assert other.replay("c") and other.replay("b")


async def test_execution_registry_task_lifecycle_and_shutdown() -> None:
    registry = ExecutionRegistry()

    finished = asyncio.create_task(asyncio.sleep(0))
    registry.register("s-done", task=finished)
    await finished
    await asyncio.sleep(0)
    assert registry.task_of("s-done") is None
    assert registry.has_active("s-done") is False
    assert registry.count() == 0

    async def forever() -> None:
        await asyncio.sleep(30)

    running = asyncio.create_task(forever())
    event = registry.register("s-run", task=running)
    assert registry.has_active("s-run") is True
    assert registry.task_of("s-run") is running
    assert registry.count() == 1

    await registry.shutdown()
    assert running.cancelled() is True
    assert event.is_set() is True
    assert registry.count() == 0
    assert registry.has_active("s-run") is False


def test_chat_sse_resume_replays_without_starting_new_run(client, app) -> None:
    _install_fake_llm(app, _general_then_answer("你好，我是差旅助手。"))
    headers = login(client)

    status, first_body = _sse_post(client, headers, "sess-resume", "随便聊聊吧")
    assert status == 200
    first_events = _parse_events(first_body)
    assert first_events and first_events[-1]["type"] == "done"
    done_seq = first_events[-1]["seq"]

    # Reconnect from the beginning: events are replayed, no LLM call is made (script is exhausted).
    status, resume_body = _sse_post(client, headers, "sess-resume", "随便聊聊吧", last_event_id="0")
    assert status == 200
    resumed = _parse_events(resume_body)
    assert [e["seq"] for e in resumed] == [e["seq"] for e in first_events]
    assert resumed[-1]["type"] == "done"
    assert "处理失败" not in resume_body

    # Reconnect from the middle: only events after the cursor are replayed.
    middle_seq = first_events[0]["seq"]
    status, tail_body = _sse_post(client, headers, "sess-resume", "随便聊聊吧", last_event_id=str(middle_seq))
    tail_events = _parse_events(tail_body)
    assert tail_events and all(e["seq"] > middle_seq for e in tail_events)
    assert tail_events[-1]["seq"] == done_seq

    history = client.get("/api/chat/sess-resume/messages", headers=headers).json()["data"]
    assert [m["role"] for m in history] == ["user", "agent"]


def test_chat_sse_stale_cursor_starts_new_run(client, app) -> None:
    _install_fake_llm(app, _general_then_answer("这是一次全新的回复。"))
    headers = login(client)

    status, body = _sse_post(client, headers, "sess-stale", "随便聊聊吧", last_event_id="99")
    assert status == 200
    events = _parse_events(body)
    assert events[-1]["type"] == "done"
    assert any(e["type"] == "message" and "全新的回复" in e["data"].get("content", "") for e in events)
    history = client.get("/api/chat/sess-stale/messages", headers=headers).json()["data"]
    assert len(history) == 2
