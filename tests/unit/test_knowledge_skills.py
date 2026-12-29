"""Tests for RAG knowledge, skills, MCP client and booking persistence."""

from __future__ import annotations

import sys
from pathlib import Path

import httpx
import pytest
import respx

from gogo_travel.agent.knowledge.loaders import load_docx_documents, load_xlsx_documents
from gogo_travel.agent.knowledge.service import KnowledgeBase, load_bundled_knowledge, split_text
from gogo_travel.agent.knowledge.tools import register_knowledge_tools
from gogo_travel.agent.mcp import MCPError, MCPHttpClient, filter_tool_names
from gogo_travel.agent.runtime.toolkit import ToolContext, Toolkit
from gogo_travel.agent.skills import SkillLoader, SkillShellExecutor
from gogo_travel.agent.subagents.factory import AgentFactory
from gogo_travel.agent.tools.deps import ToolDeps
from gogo_travel.application.bookings import BookingService
from gogo_travel.core.settings import Settings
from gogo_travel.domain.ports import LLMResponse
from gogo_travel.infrastructure.db import Database
from gogo_travel.infrastructure.llm import HashEmbedder
from tests.fakes import ScriptedLLM, tool_call


def test_dataset_loaders() -> None:
    rows = load_xlsx_documents("resources/dataset/tourist_attraction.xlsx")
    assert len(rows) >= 8
    assert any("外滩" in r["content"] for r in rows)
    assert rows[0]["meta"]["城市"]

    policy = load_docx_documents("resources/dataset/business_travel_policy.docx")
    assert policy and any("住宿" in d["content"] for d in policy)
    guidelines = load_docx_documents("resources/dataset/business_travel_guidelines.docx")
    assert guidelines and any("报销" in d["content"] for d in guidelines)


def test_split_text_boundaries() -> None:
    assert split_text("") == []
    assert split_text("短文本") == ["短文本"]
    long_text = "第一句话说明住宿标准。" * 40
    chunks = split_text(long_text, max_chars=80, overlap=10)
    assert len(chunks) > 1
    assert all(chunks)
    single_long = "无标点长句" * 100
    chunks2 = split_text(single_long, max_chars=50, overlap=5)
    assert len(chunks2) > 1 and all(len(c) <= 50 for c in chunks2)


async def test_knowledge_base_ingest_and_retrieve() -> None:
    kb = KnowledgeBase(HashEmbedder(dim=64))
    docs = [
        {"content": "一线城市 P7-P8 职级住宿标准为 900 元每晚，P5-P6 为 600 元每晚。", "meta": {"heading": "住宿标准"}},
        {"content": "外滩是上海著名景点，建议傍晚前往，门票免费。", "meta": {"city": "上海"}},
    ]
    added = await kb.ingest("policy", docs)
    assert added == 2
    assert await kb.ingest("policy", docs) == 0  # idempotent by content
    assert kb.count("policy") == 2 and kb.stats()["policy"] == 2

    results = await kb.retrieve("policy", "上海住宿标准多少钱一晚", top_k=2)
    assert results and "900" in results[0]["content"]
    context = await kb.build_context("policy", "外滩门票")
    assert context.startswith("[1]")
    assert await kb.retrieve("missing", "任意") == []


async def test_bundled_knowledge_and_tools() -> None:
    kb = KnowledgeBase(HashEmbedder(dim=128))
    report = await load_bundled_knowledge(kb, "resources/dataset")
    assert set(report) == {"attractions", "corporate_travel_policy", "corporate_travel_guidelines"}
    assert all(v > 0 for v in report.values())

    toolkit = Toolkit()
    register_knowledge_tools(toolkit, kb)
    result = await toolkit.execute("search_attractions", {"query": "上海 外滩 景点", "top_k": 2}, ToolContext())
    assert result.ok and "外滩" in result.content

    empty_toolkit = Toolkit()
    register_knowledge_tools(empty_toolkit, None)
    no_result = await empty_toolkit.execute("search_travel_policy", {"query": "anything"}, ToolContext())
    assert "知识库未初始化" in no_result.content


def test_skill_loader_and_frontmatter() -> None:
    loader = SkillLoader("resources/skills")
    names = loader.names()
    assert {"tuniu-cli", "flight-manager", "flyai", "rolling-go-hotel", "reimbursement", "html-plan"} <= set(names)
    tuniu = loader.get("tuniu-cli")
    assert tuniu is not None
    assert "途牛" in tuniu.description
    assert "tuniu-cli flight search" in tuniu.instructions
    assert "tuniu-cli" in loader.catalog_prompt()
    assert loader.get("missing") is None


async def test_skill_shell_executor_whitelist_timeout_and_injection(tmp_path) -> None:
    executor = SkillShellExecutor(timeout_seconds=5)
    assert "白名单" in (executor.validate(["rm", "-rf", "/"]) or "")
    assert "非法控制字符" in (executor.validate(["tuniu-cli", "a\nb"]) or "")
    assert executor.validate(["tuniu-cli", "flight", "search"]) is None
    blocked = await executor.run(["bash", "-c", "echo hi"])
    assert blocked.ok is False and "白名单" in (blocked.error or "")

    python_bin = "python" if sys.platform != "win32" else "python.exe"
    py_names = ("python", "python.exe", Path(sys.executable).name)
    py_executor = SkillShellExecutor(allowed_binaries=py_names, timeout_seconds=10, workdir=tmp_path)
    ok = await py_executor.run([sys.executable, "-c", "print('hello skill')"])
    assert ok.ok is True and "hello skill" in ok.stdout
    failed = await py_executor.run([sys.executable, "-c", "import sys; sys.exit(3)"])
    assert failed.ok is False and failed.exit_code == 3

    slow = SkillShellExecutor(allowed_binaries=py_names, timeout_seconds=0.3)
    timed_out = await slow.run([sys.executable, "-c", "import time; time.sleep(3)"])
    assert timed_out.ok is False and timed_out.error == "命令执行超时"

    injected = SkillShellExecutor.inject_key("tuniu-cli", {"A": "1"}, "secret")
    assert injected["TUNIU_API_KEY"] == "secret" and injected["A"] == "1"
    assert "TUNIU_API_KEY" not in SkillShellExecutor.inject_key("html-plan", {}, "secret")
    assert python_bin


async def test_mcp_http_client_list_call_and_errors() -> None:
    endpoint = "https://mcp.test/mcp"
    import json

    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        method = payload.get("method")
        rid = payload.get("id")
        if method == "tools/list":
            return httpx.Response(
                200,
                json={
                    "jsonrpc": "2.0",
                    "id": rid,
                    "result": {
                        "tools": [{"name": "city_weather_now"}, {"name": "city_weather_15d"}, {"name": "other"}]
                    },
                },
            )
        if method == "tools/call":
            return httpx.Response(
                200,
                json={"jsonrpc": "2.0", "id": rid, "result": {"content": [{"type": "text", "text": "晴 20度"}]}},
            )
        return httpx.Response(
            200, json={"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": "not found"}}
        )

    with respx.mock(assert_all_called=False) as mock:
        mock.post(endpoint).mock(side_effect=handler)
        client = MCPHttpClient(endpoint)
        tools = await client.list_tools()
        assert filter_tool_names(tools, ["city_weather_now", "city_weather_15d"]) == [
            "city_weather_now",
            "city_weather_15d",
        ]
        filtered = await client.safe_list_tools(["city_weather_now"])
        assert [t["name"] for t in filtered] == ["city_weather_now"]
        result = await client.call_tool("city_weather_now", {"city": "上海"})
        assert result["content"][0]["text"] == "晴 20度"
        with pytest.raises(MCPError):
            await client.rpc("unknown/method")

    with respx.mock(assert_all_called=False) as mock:
        mock.post(endpoint).mock(return_value=httpx.Response(500, json={}))
        broken = MCPHttpClient(endpoint)
        assert await broken.safe_list_tools() == []
        with pytest.raises(MCPError):
            await broken.list_tools()


async def test_booking_service_idempotent_persistence() -> None:
    db = Database("sqlite+aiosqlite:///:memory:")
    await db.create_all()
    async with db.session() as session:
        service = BookingService(session)
        first = await service.record_external(
            user_id="u_001",
            platform="tuniu",
            biz_type="FLIGHT",
            external_order_no="TN-9001",
            title="北京→上海",
            total_amount=1280,
        )
        again = await service.record_external(
            user_id="u_001", platform="tuniu", biz_type="FLIGHT", external_order_no="TN-9001", status="CANCELLED"
        )
        assert first.booking_id == again.booking_id
        assert again.status.value == "CANCELLED"
        items, total = await service.list_user_bookings("u_001")
        assert total == 1 and items[0].total_amount == 1280.0
        third = await service.record_external(
            user_id="u_001", platform="rolling-go-hotel", biz_type="HOTEL", external_order_no="RGH-1", title="全季酒店"
        )
        assert third.booking_id != first.booking_id
    await db.dispose()


async def test_info_agent_with_knowledge_tools() -> None:
    db = Database("sqlite+aiosqlite:///:memory:")
    await db.create_all()
    kb = KnowledgeBase(HashEmbedder(dim=128))
    await kb.ingest("attractions", [{"content": "外滩是上海著名景点，夜景知名，门票免费。", "meta": {"city": "上海"}}])
    async with db.session() as session:
        deps = ToolDeps(session=session, user_id="u_001", settings=Settings(_env_file=None, environment="test"))
        llm = ScriptedLLM(
            [
                tool_call("k1", "search_attractions", {"query": "上海外滩", "top_k": 2}),
                LLMResponse(content="推荐去外滩看夜景，门票免费。"),
            ]
        )
        factory = AgentFactory(
            settings=deps.settings,
            llm=llm,
            bus=None,  # type: ignore[arg-type]
            extra_tool_registrars={"knowledge": lambda toolkit, _deps: register_knowledge_tools(toolkit, kb)},
        )
        agent = factory.build("info", deps=deps, session_id="s-kb")
        assert "search_attractions" in agent.toolkit.names()
        result = await agent.run("上海有什么值得去的景点")
        assert "外滩" in result.text
        assert "search_attractions" in result.tool_calls
    await db.dispose()
