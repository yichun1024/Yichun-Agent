"""Tests for conversation title derivation, regeneration and follow-up suggestions."""

from __future__ import annotations

from gogo_travel.agent.bootstrap import build_pipeline
from gogo_travel.application.chat import ChatService
from gogo_travel.application.insights import (
    DEFAULT_TITLE,
    ConversationInsights,
    derive_title,
    fallback_suggestions,
)
from gogo_travel.core.settings import Settings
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


def test_derive_title_rules() -> None:
    assert derive_title("你好，上海住宿标准是多少？") == "上海住宿标准是多少"
    assert derive_title("帮我规划一下去上海的周末行程") == "规划一下去上海的周末行程"
    assert derive_title("   ？！ ") == DEFAULT_TITLE
    long_text = "我下周三要去上海出差三天顺便看看外滩和迪士尼然后回北京"
    title = derive_title(long_text)
    assert len(title) == 18 and title.endswith("…")
    assert derive_title("北京到上海的高铁票。顺便看看酒店") == "北京到上海的高铁票"


async def test_insights_title_sanitization_and_fallback() -> None:
    settings = Settings(_env_file=None, environment="test", llm_fast_model="qwen-turbo")
    llm = ScriptedLLM([LLMResponse(content="「上海差旅规划」\n这是解释")])
    insights = ConversationInsights(llm=llm, settings=settings)
    assert await insights.generate_title("帮我规划去上海") == "上海差旅规划"
    assert llm.calls[0]["model"] == "qwen-turbo"

    broken = ConversationInsights(llm=ScriptedLLM(), settings=settings)
    assert await broken.generate_title("帮我规划去上海") == derive_title("帮我规划去上海")

    overlong = ConversationInsights(llm=ScriptedLLM([LLMResponse(content="非" * 30)]), settings=settings)
    assert await overlong.generate_title("帮我规划去上海") == derive_title("帮我规划去上海")


def test_suggestion_parser_handles_fences_and_noise() -> None:
    fenced = '```json\n["查天气", "查天气", "看预订", "规划行程", "多余的问题"]\n```'
    assert ConversationInsights._parse_suggestions(fenced) == ["查天气", "看预订", "规划行程"]
    assert ConversationInsights._parse_suggestions("no json here") == []
    assert ConversationInsights._parse_suggestions("{}") == []
    assert ConversationInsights._parse_suggestions("") == []


def test_chat_auto_sets_title_on_first_turn_only(client, app) -> None:
    fake = _install_fake_llm(
        app,
        [
            LLMResponse(content="建议周六出发去上海，周日返回。"),
            LLMResponse(content="上海住宿标准为 900 元/晚。"),
        ],
    )
    headers = login(client)

    first = client.post(
        "/api/chat/sess-title-1",
        headers=headers,
        json={"message": "帮我规划一下去上海的周末行程", "stream": False},
    )
    assert first.status_code == 200, first.text
    data = first.json()["data"]
    expected = derive_title("帮我规划一下去上海的周末行程")
    assert data["title"] == expected and data["title"] != DEFAULT_TITLE
    assert "建议" in data["text"]

    conversations = client.get("/api/chat/conversations", headers=headers).json()["data"]
    assert conversations["items"][0]["title"] == expected

    second = client.post(
        "/api/chat/sess-title-1",
        headers=headers,
        json={"message": "上海住宿标准是多少", "stream": False},
    )
    assert second.status_code == 200, second.text
    assert second.json()["data"]["title"] == expected
    assert len(fake.calls) == 2

    # DONE event carries the title for streaming clients
    history = app.state.bus.replay("sess-title-1", 0)
    done_events = [event for event in history if event.type == "done"]
    assert done_events and done_events[0].data["title"] == expected
    assert done_events[-1].data["title"] == expected


def test_regenerate_title_with_llm_and_tenant_isolation(client, app) -> None:
    _install_fake_llm(app, [LLMResponse(content="上海住宿标准为 900 元/晚。")])
    headers = login(client)
    assert (
        client.post(
            "/api/chat/sess-title-2",
            headers=headers,
            json={"message": "上海住宿标准是多少", "stream": False},
        ).status_code
        == 200
    )

    _install_fake_llm(app, [LLMResponse(content="「上海住宿咨询」\n解释文字")])
    resp = client.post("/api/chat/sess-title-2/title", headers=headers)
    assert resp.status_code == 200, resp.text
    assert resp.json()["data"]["title"] == "上海住宿咨询"
    conversations = client.get("/api/chat/conversations", headers=headers).json()["data"]
    assert conversations["items"][0]["title"] == "上海住宿咨询"

    assert client.post("/api/chat/unknown-session/title", headers=headers).status_code == 404
    bob_headers = login(client, "bob", "bob123")
    assert client.post("/api/chat/sess-title-2/title", headers=bob_headers).status_code == 404
    assert client.post("/api/chat/sess-title-2/title").status_code == 401


def test_suggestions_llm_then_rule_fallback(client, app) -> None:
    _install_fake_llm(app, [LLMResponse(content="上海住宿标准为 900 元/晚。")])
    headers = login(client)
    assert (
        client.post(
            "/api/chat/sess-sug-1",
            headers=headers,
            json={"message": "上海住宿标准是多少", "stream": False},
        ).status_code
        == 200
    )

    _install_fake_llm(app, [LLMResponse(content='```json\n["帮我查天气","查看预订记录","规划行程"]\n```')])
    first = client.get("/api/chat/sess-sug-1/suggestions", headers=headers)
    assert first.status_code == 200, first.text
    assert first.json()["data"]["suggestions"] == ["帮我查天气", "查看预订记录", "规划行程"]

    # No scripted response left -> LLM error is swallowed and deterministic suggestions are returned
    second = client.get("/api/chat/sess-sug-1/suggestions", headers=headers)
    assert second.status_code == 200, second.text
    assert second.json()["data"]["suggestions"] == fallback_suggestions("master")

    events = app.state.bus.replay("sess-sug-1", 0)
    assert any(event.type == "suggestions" for event in events)

    headers_bob = login(client, "bob", "bob123")
    assert client.get("/api/chat/sess-sug-1/suggestions", headers=headers_bob).status_code == 404
    assert client.get("/api/chat/unknown-session/suggestions", headers=headers).status_code == 404
    assert client.get("/api/chat/sess-sug-1/suggestions").status_code == 401
