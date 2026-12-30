"""Tests for the A2A protocol: agent card and JSON-RPC message/send + tasks/get."""

from __future__ import annotations

from gogo_travel.agent.bootstrap import build_pipeline
from gogo_travel.application.chat import ChatService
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


def _send(text: str, *, context_id: str = "ctx-a2a-1", request_id: int = 1) -> dict:
    return {
        "jsonrpc": "2.0",
        "id": request_id,
        "method": "message/send",
        "params": {
            "contextId": context_id,
            "message": {
                "role": "user",
                "messageId": "m-1",
                "parts": [{"kind": "text", "text": text}],
            },
        },
    }


def test_agent_card_is_public_and_lists_skills(client) -> None:
    card = client.get("/.well-known/agent-card.json")
    assert card.status_code == 200
    data = card.json()
    assert data["name"] and data["version"]
    assert data["url"].endswith("/api/a2a")
    assert data["protocolVersion"]
    assert data["capabilities"]["streaming"] is False
    skill_ids = {skill["id"] for skill in data["skills"]}
    assert {"master", "info", "itinerary_plan", "booking", "reimbursement"} <= skill_ids

    legacy = client.get("/.well-known/agent.json")
    assert legacy.status_code == 200 and legacy.json()["url"] == data["url"]


def test_a2a_requires_auth(client) -> None:
    assert client.post("/api/a2a", json=_send("上海住宿标准是多少")).status_code == 401


def test_a2a_message_send_tasks_get_and_context_continuation(client, app) -> None:
    _install_fake_llm(
        app,
        [
            LLMResponse(content="上海住宿标准为 900 元/晚。"),
            LLMResponse(content="已为你再次确认：900 元/晚。"),
        ],
    )
    headers = login(client)

    sent = client.post("/api/a2a", headers=headers, json=_send("上海住宿标准是多少"))
    assert sent.status_code == 200, sent.text
    body = sent.json()
    assert body["jsonrpc"] == "2.0" and body["id"] == 1
    task = body["result"]
    assert task["id"].startswith("task_")
    assert task["contextId"] == "ctx-a2a-1"
    assert task["status"]["state"] == "completed"
    assert "900" in task["artifacts"][0]["parts"][0]["text"]
    assert len(task["history"]) == 2
    assert task["metadata"]["agent"] == "master"
    assert task["metadata"]["reason"] == "master_default"

    fetched = client.post(
        "/api/a2a",
        headers=headers,
        json={"jsonrpc": "2.0", "id": 2, "method": "tasks/get", "params": {"id": task["id"]}},
    ).json()
    assert fetched["result"]["id"] == task["id"]
    assert fetched["result"]["artifacts"][0]["parts"][0]["text"] == task["artifacts"][0]["parts"][0]["text"]

    # same contextId continues the same conversation
    second = client.post("/api/a2a", headers=headers, json=_send("上海住宿标准是多少", request_id=3)).json()
    assert second["result"]["status"]["state"] == "completed"
    assert second["result"]["id"] != task["id"]
    messages = client.get("/api/chat/ctx-a2a-1/messages", headers=headers).json()["data"]
    assert len(messages) == 4
    assert messages[-1]["agent_name"] == "master"


def test_a2a_error_handling_and_failed_task(client, app) -> None:
    _install_fake_llm(app, [])
    headers = login(client)

    invalid_request = client.post("/api/a2a", headers=headers, json={"id": 1, "method": "message/send"}).json()
    assert invalid_request["error"]["code"] == -32600

    bad_params = client.post(
        "/api/a2a",
        headers=headers,
        json={"jsonrpc": "2.0", "id": 2, "method": "message/send", "params": {"message": {"parts": []}}},
    ).json()
    assert bad_params["error"]["code"] == -32602

    unknown_method = client.post(
        "/api/a2a", headers=headers, json={"jsonrpc": "2.0", "id": 3, "method": "tasks/cancel", "params": {}}
    ).json()
    assert unknown_method["error"]["code"] == -32601

    missing_task = client.post(
        "/api/a2a", headers=headers, json={"jsonrpc": "2.0", "id": 4, "method": "tasks/get", "params": {"id": "nope"}}
    ).json()
    assert missing_task["error"]["code"] == -32001

    no_id = client.post(
        "/api/a2a", headers=headers, json={"jsonrpc": "2.0", "id": 5, "method": "tasks/get", "params": {}}
    ).json()
    assert no_id["error"]["code"] == -32602

    # LLM script is exhausted -> task finishes in failed state instead of crashing the RPC
    failed = client.post("/api/a2a", headers=headers, json=_send("上海住宿标准是多少", request_id=6)).json()
    assert "result" in failed
    task = failed["result"]
    assert task["status"]["state"] == "failed"
    assert task["metadata"]["error"]
    stored = client.post(
        "/api/a2a",
        headers=headers,
        json={"jsonrpc": "2.0", "id": 7, "method": "tasks/get", "params": {"id": task["id"]}},
    ).json()
    assert stored["result"]["status"]["state"] == "failed"
