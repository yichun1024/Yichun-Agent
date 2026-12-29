"""End-to-end chat API tests (non-stream + SSE) using a scripted LLM."""

from __future__ import annotations

import json

from gogo_travel.agent.bootstrap import build_pipeline
from gogo_travel.application.chat import ChatService
from gogo_travel.domain.ports import LLMResponse
from tests.conftest import login
from tests.fakes import ScriptedLLM, tool_call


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


def test_chat_non_stream_master_delegation(client, app) -> None:
    _install_fake_llm(
        app,
        [
            tool_call("c1", "subAgent", {"agent_name": "info", "input": "上海住宿标准是多少"}),
            tool_call("c2", "query_travel_policy", {"city": "上海"}),
            LLMResponse(content="上海（一线）P7 职级住宿标准为 900 元/晚。"),
            LLMResponse(content="已为你查询：上海住宿标准为 900 元/晚。"),
        ],
    )
    headers = login(client)
    resp = client.post(
        "/api/chat/sess-chat-1", headers=headers, json={"message": "上海住宿标准是多少", "stream": False}
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["agent"] == "master"
    assert "900" in data["text"]
    assert data["reason"] == "master_default"
    assert data["intent"]["intents"][0]["intent"] == "info"

    history = client.get("/api/chat/sess-chat-1/messages", headers=headers).json()["data"]
    assert [m["role"] for m in history] == ["user", "agent"]
    assert "900" in history[1]["content"]
    conversations = client.get("/api/chat/conversations", headers=headers).json()["data"]
    assert conversations["total"] == 1


def test_chat_sse_stream_emits_events(client, app) -> None:
    _install_fake_llm(
        app,
        [
            tool_call("c1", "subAgent", {"agent_name": "info", "input": "上海天气怎么样"}),
            tool_call("c2", "query_weather", {"city": "上海"}),
            LLMResponse(content="当前未配置天气服务，无法获取上海实时天气。"),
            LLMResponse(content="抱歉，暂时查不到上海实时天气。"),
        ],
    )
    headers = login(client)
    with client.stream(
        "POST",
        "/api/chat/sess-sse-1",
        headers=headers,
        json={"message": "上海天气怎么样", "stream": True},
    ) as resp:
        assert resp.status_code == 200, resp.read()
        body = "".join(resp.iter_text())

    event_names = [line.split(":", 1)[1].strip() for line in body.splitlines() if line.startswith("event:")]
    assert "thinking" in event_names
    assert "progress" in event_names
    assert "message" in event_names
    assert "done" in event_names
    assert "agent-switch" in event_names
    # every data line is valid JSON with required keys
    data_lines = [line.split(":", 1)[1].strip() for line in body.splitlines() if line.startswith("data:")]
    assert data_lines and all({"type", "session_id", "data", "seq"} <= set(json.loads(line)) for line in data_lines)

    msgs = client.get("/api/chat/sess-sse-1/messages", headers=headers).json()["data"]
    assert len(msgs) == 2 and "天气" in msgs[1]["content"]


def test_chat_requires_auth_and_interrupt_route(client, app) -> None:
    assert client.post("/api/chat/sess-x", json={"message": "你好"}).status_code == 401

    headers = login(client)
    event = app.state.executions.register("sess-run")
    resp = client.post("/api/chat/sess-run/interrupt", headers=headers)
    assert resp.status_code == 200
    assert resp.json()["data"]["interrupted"] is True
    assert event.is_set() is True
    # interrupting unknown session is a no-op
    again = client.post("/api/chat/unknown-session/interrupt", headers=headers)
    assert again.json()["data"]["interrupted"] is False


def test_chat_respond_continues_conversation(client, app) -> None:
    _install_fake_llm(
        app,
        [
            LLMResponse(content='{"intents":[{"intent":"general","confidence":"low","confidence_score":0.2}]}'),
            LLMResponse(content="好的，已收到你的补充信息。"),
        ],
    )
    headers = login(client)
    resp = client.post(
        "/api/chat/respond",
        headers=headers,
        json={"session_id": "sess-respond", "interaction_id": "ask_1", "answer": "舱位选公务舱"},
    )
    assert resp.status_code == 200, resp.text
    assert "已收到" in resp.json()["data"]["text"]
    msgs = client.get("/api/chat/sess-respond/messages", headers=headers).json()["data"]
    assert "公务舱" in msgs[0]["content"]
