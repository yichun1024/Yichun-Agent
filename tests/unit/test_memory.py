"""Tests for long-term memory extraction, API, recall injection and migration."""

from __future__ import annotations

from fastapi.testclient import TestClient

from gogo_travel.agent.bootstrap import build_pipeline
from gogo_travel.application.chat import ChatService
from gogo_travel.application.memory import MemoryService, extract_memories
from gogo_travel.core.settings import Settings
from gogo_travel.domain.ports import LLMResponse
from gogo_travel.main import create_app
from tests.conftest import login, run_db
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


def test_extract_memories_patterns() -> None:
    assert extract_memories("我常住上海，喜欢靠窗座位") == [
        ("常住城市：上海", "profile"),
        ("偏好：靠窗座位", "preference"),
    ]
    assert extract_memories("我的职级是P7") == [("职级：P7", "profile")]
    assert extract_memories("我不吃辣") == [("不喜欢/忌口：辣", "constraint")]
    assert extract_memories("以后都帮我选靠窗座位") == [("默认要求：靠窗座位", "preference")]
    assert extract_memories("记住：报销要附上行程单") == [("报销要附上行程单", "fact")]
    assert extract_memories("上海住宿标准是多少") == []
    assert extract_memories("   ") == []


async def test_memory_repository_dedupe_soft_delete(tmp_path) -> None:
    from gogo_travel.infrastructure.db import Database

    db = Database(f"sqlite+aiosqlite:///{tmp_path.as_posix()}/mem.db")
    await db.create_all()
    try:
        async with db.session() as session:
            service = MemoryService(session)
            item, created = await service.add("u1", "喜欢靠窗座位", "preference")
            assert created is True and item["category"] == "preference" and item["source"] == "manual"
            again, created_again = await service.add("u1", "  喜欢靠窗座位 ", "preference")
            assert created_again is False and again["memory_id"] == item["memory_id"]
            assert len(await service.list_memories("u1")) == 1

            removed = await service.remove("u1", item["memory_id"])
            assert removed is True and await service.list_memories("u1") == []
            assert await service.remove("u1", item["memory_id"]) is False

            # soft-deleted content can be remembered again (reactivated, no duplicate row)
            restored, created_third = await service.add("u1", "喜欢靠窗座位", "preference")
            assert created_third is True and restored["memory_id"] == item["memory_id"]
            assert await service.clear("u1") == 1
            assert await service.list_memories("u1") == []
    finally:
        await db.dispose()


def test_memory_api_crud_and_tenant_isolation(client) -> None:
    headers = login(client)
    created = client.post("/api/memories", headers=headers, json={"content": "喜欢靠窗座位", "category": "preference"})
    assert created.status_code == 200, created.text
    data = created.json()["data"]
    assert data["created"] is True
    memory_id = data["memory"]["memory_id"]
    assert data["memory"]["content"] == "喜欢靠窗座位"

    dup = client.post("/api/memories", headers=headers, json={"content": "喜欢靠窗座位", "category": "preference"})
    assert dup.json()["data"]["created"] is False

    listed = client.get("/api/memories", headers=headers).json()["data"]
    assert listed["total"] == 1 and listed["items"][0]["memory_id"] == memory_id

    invalid = client.post("/api/memories", headers=headers, json={"content": "xxx", "category": "nope"})
    assert invalid.status_code == 422
    short = client.post("/api/memories", headers=headers, json={"content": "x", "category": "fact"})
    assert short.status_code == 422

    bob = login(client, "bob", "bob123")
    assert client.get("/api/memories", headers=bob).json()["data"]["total"] == 0
    assert client.delete(f"/api/memories/{memory_id}", headers=bob).status_code == 404
    assert client.delete("/api/memories", headers=bob).json()["data"]["deleted"] == 0

    deleted = client.delete(f"/api/memories/{memory_id}", headers=headers)
    assert deleted.status_code == 200 and deleted.json()["data"]["deleted"] is True
    assert client.get("/api/memories", headers=headers).json()["data"]["total"] == 0
    assert client.delete(f"/api/memories/{memory_id}", headers=headers).status_code == 404
    assert client.delete("/api/memories").status_code == 401


def test_chat_extracts_and_recalls_memories(client, app) -> None:
    fake = _install_fake_llm(
        app,
        [
            LLMResponse(content="上海住宿标准为 900 元/晚。"),
            LLMResponse(content="已结合你的偏好为你查询。"),
        ],
    )
    headers = login(client)
    first = client.post(
        "/api/chat/sess-mem-1",
        headers=headers,
        json={"message": "帮我查一下上海住宿标准，我常住上海，喜欢靠窗座位", "stream": False},
    )
    assert first.status_code == 200, first.text

    memories = client.get("/api/memories", headers=headers).json()["data"]
    contents = [item["content"] for item in memories["items"]]
    assert "常住城市：上海" in contents
    assert "偏好：靠窗座位" in contents
    assert all(item["source"] == "chat" for item in memories["items"])

    second = client.post(
        "/api/chat/sess-mem-1",
        headers=headers,
        json={"message": "上海住宿标准是多少", "stream": False},
    )
    assert second.status_code == 200, second.text
    system_prompt = fake.calls[-1]["messages"][0]["content"]
    assert "## 用户长期记忆" in system_prompt
    assert "常住城市：上海" in system_prompt and "偏好：靠窗座位" in system_prompt

    # only the latest 8 memories are injected
    async def _seed_many(session) -> None:
        service = MemoryService(session)
        for i in range(10):
            await service.add("u_001", f"测试记忆 {i}", "fact")

    run_db(app, _seed_many)
    memories = client.get("/api/memories", headers=headers).json()["data"]
    assert memories["total"] == 12


def test_memory_can_be_disabled_for_chat_but_api_still_works(tmp_path) -> None:
    settings = Settings(
        _env_file=None,
        environment="test",
        database_url=f"sqlite+aiosqlite:///{tmp_path.as_posix()}/mem-off.db",
        data_dir=str(tmp_path / "data"),
        jwt_secret="test-secret-key",
        cache_backend="memory",
        seed_on_startup=True,
        dashscope_api_key="",
        longterm_memory_enabled=False,
    )
    with TestClient(create_app(settings)) as client:
        app = client.app  # type: ignore[attr-defined]
        fake = _install_fake_llm(app, [LLMResponse(content="上海住宿标准为 900 元/晚。")])
        headers = login(client)
        resp = client.post(
            "/api/chat/sess-mem-off",
            headers=headers,
            json={"message": "帮我查一下上海住宿标准，我常住上海", "stream": False},
        )
        assert resp.status_code == 200, resp.text
        assert "用户长期记忆" not in fake.calls[-1]["messages"][0]["content"]
        assert client.get("/api/memories", headers=headers).json()["data"]["total"] == 0

        # manual management API remains available
        manual = client.post(
            "/api/memories", headers=headers, json={"content": "喜欢靠窗座位", "category": "preference"}
        )
        assert manual.status_code == 200
        assert client.get("/api/memories", headers=headers).json()["data"]["total"] == 1
