"""Tests for prompt loader, planner engine, review engine and agent assembly/delegation."""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from gogo_travel.agent.prompts import PromptError, PromptLoader
from gogo_travel.agent.runtime.events import EventBus
from gogo_travel.agent.runtime.toolkit import ToolContext, Toolkit
from gogo_travel.agent.subagents.base import SUBAGENT_SPECS
from gogo_travel.agent.subagents.factory import AgentFactory
from gogo_travel.agent.tools.deps import ToolDeps
from gogo_travel.agent.tools.planner import plan_round_trip, register_planner_tools
from gogo_travel.agent.tools.review import register_review_tools, review_option
from gogo_travel.core.settings import Settings
from gogo_travel.domain.models import (
    ItineraryOption,
    PlanCandidate,
    UserProfile,
)
from gogo_travel.domain.ports import LLMResponse
from gogo_travel.infrastructure.db import Database
from gogo_travel.infrastructure.repositories import UserRepository
from gogo_travel.infrastructure.seed import seed_defaults
from tests.fakes import ScriptedLLM, tool_call


def test_prompt_loader_includes_and_version() -> None:
    loader = PromptLoader("resources/prompts")
    master = loader.load("master")
    assert "{{subagents}}" in master
    assert "通用约束" in master  # included fragment
    assert "{{include" not in master
    v1 = loader.version("master")
    assert len(v1) == 12
    loader.clear_cache()
    assert loader.version("master") == v1
    assert loader.load("info.md") == loader.load("info")


def test_prompt_loader_cycle_and_missing(tmp_path) -> None:
    (tmp_path / "a.md").write_text("A {{include:b}}", encoding="utf-8")
    (tmp_path / "b.md").write_text("B {{include:a}}", encoding="utf-8")
    loader = PromptLoader(tmp_path)
    with pytest.raises(PromptError) as exc:
        loader.load("a")
    assert "cycle" in str(exc.value)
    with pytest.raises(PromptError):
        loader.load("missing")


def _candidate(title: str, price: float, **kwargs) -> PlanCandidate:
    return PlanCandidate(title=title, price=price, **kwargs)


def test_planner_returns_four_archetypes() -> None:
    outbound = [
        _candidate("早班经济", 800, duration_minutes=130, attributes={"seat": "靠窗", "from": "北京", "to": "上海"}),
        _candidate("晚班舒适", 1200, duration_minutes=120, attributes={"seat": "过道", "from": "北京", "to": "上海"}),
    ]
    hotels = [
        _candidate("汉庭", 300, attributes={"brand": "汉庭", "star": 2, "level": "经济型", "rating": 4.2}),
        _candidate("全季", 500, attributes={"brand": "全季", "star": 4, "level": "舒适型", "rating": 4.7}),
    ]
    inbound = [_candidate("返程高铁", 600, duration_minutes=270, attributes={"from": "上海", "to": "北京"})]

    options = plan_round_trip(outbound=outbound, hotels=hotels, inbound=inbound, nights=2, budget_total=3000)
    labels = [o.label for o in options]
    assert labels[0] == "经济"
    assert "舒适" in labels and "时效" in labels and "均衡" in labels
    cheapest = options[0]
    assert cheapest.total_price == 800 + 300 * 2 + 600
    assert all(o.policy_pass for o in options)
    assert any("总价最低" in o.reasons for o in options)

    over_budget = plan_round_trip(outbound=outbound, hotels=hotels, inbound=inbound, nights=2, budget_total=1000)
    assert all(not o.policy_pass or o.total_price <= 1000 for o in over_budget)


def test_planner_preferences_and_empty() -> None:
    option = ItineraryOption(
        outbound=_candidate("早班", 800, attributes={"seat": "靠窗"}),
        hotel=_candidate("全季", 500, attributes={"brand": "全季", "level": "舒适型"}),
        inbound=_candidate("返程", 600),
        total_price=2400,
    )
    report = review_option(
        option,
        origin="北京",
        destination="上海",
        budget_total=3000,
        preferences={"seat": "靠窗", "hotel_brand": "全季", "hotel_level": "舒适型"},
        context={"departure_date": "2027-01-10", "return_date": "2027-01-12"},
    )
    pref = next(c for c in report.checks if c.dimension.value == "preference")
    assert pref.passed and pref.score == 100

    assert plan_round_trip(outbound=[], hotels=[], inbound=[], nights=1) == []


async def test_planner_tool_and_errors() -> None:
    toolkit = Toolkit()
    register_planner_tools(toolkit)
    ctx = ToolContext()
    base = {
        "origin": "北京",
        "destination": "上海",
        "departure_date": "2027-01-10",
        "return_date": "2027-01-12",
        "outbound": [{"title": "G1", "price": 500, "duration_minutes": 270}],
        "hotels": [{"title": "全季", "price": 400}],
        "inbound": [{"title": "G2", "price": 500, "duration_minutes": 270}],
    }
    result = await toolkit.execute("plan_itinerary", base, ctx)
    assert result.ok is True and "经济" in result.content
    empty = await toolkit.execute("plan_itinerary", {**base, "outbound": [], "hotels": [], "inbound": []}, ctx)
    assert "没有可用候选" in empty.content
    bad_date = await toolkit.execute("plan_itinerary", {**base, "departure_date": "not-a-date"}, ctx)
    assert "日期格式" in bad_date.content


def _full_option() -> ItineraryOption:
    dep = datetime(2027, 1, 10, 9, 0)
    return ItineraryOption(
        label="均衡",
        outbound=PlanCandidate(
            title="MU5101",
            price=900,
            depart_time=dep,
            arrive_time=dep + timedelta(minutes=130),
            attributes={"from": "北京", "to": "上海", "seat": "靠窗"},
        ),
        hotel=PlanCandidate(title="全季", price=450, attributes={"brand": "全季", "level": "舒适型", "rating": 4.7}),
        inbound=PlanCandidate(
            title="MU5102",
            price=900,
            depart_time=dep + timedelta(days=2, hours=8),
            arrive_time=dep + timedelta(days=2, hours=10, minutes=10),
            attributes={"from": "上海", "to": "北京", "seat": "靠窗"},
        ),
        total_price=900 + 450 * 2 + 900,
    )


def test_review_engine_all_pass_and_failures() -> None:
    option = _full_option()
    report = review_option(
        option,
        origin="北京",
        destination="上海",
        budget_total=3600,
        preferences={"seat": "靠窗", "hotel_brand": "全季"},
        context={"departure_date": "2027-01-10", "return_date": "2027-01-12"},
    )
    assert len(report.checks) == 6
    assert report.passed is True
    assert report.score == 100.0
    assert "通过" in report.summary

    over = review_option(option, origin="北京", destination="上海", budget_total=2000)
    budget = next(c for c in over.checks if c.dimension.value == "budget")
    assert budget.passed is False and budget.severity.value == "HIGH"
    assert over.passed is False and "未通过" in over.summary

    incomplete = ItineraryOption(outbound=option.outbound, hotel=None, inbound=option.inbound, total_price=100)
    miss = review_option(incomplete, origin="北京", destination="上海")
    comp = next(c for c in miss.checks if c.dimension.value == "completeness")
    assert comp.passed is False and "缺少酒店" in comp.message

    wrong_od = ItineraryOption(
        outbound=PlanCandidate(title="X", price=100, attributes={"from": "上海", "to": "北京"}),
        hotel=option.hotel,
        inbound=PlanCandidate(title="Y", price=100, attributes={"from": "北京", "to": "上海"}),
        total_price=100,
    )
    od = review_option(wrong_od, origin="北京", destination="上海")
    assert next(c for c in od.checks if c.dimension.value == "origin_destination").passed is False

    bad_time = ItineraryOption(
        outbound=PlanCandidate(
            title="Z", price=100, depart_time=datetime(2027, 1, 10, 12), arrive_time=datetime(2027, 1, 10, 11)
        ),
        hotel=option.hotel,
        inbound=option.inbound,
        total_price=100,
    )
    timing = review_option(bad_time, origin="北京", destination="上海")
    assert next(c for c in timing.checks if c.dimension.value == "timing").passed is False

    long_route = ItineraryOption(
        outbound=PlanCandidate(title="L", price=100, duration_minutes=500),
        hotel=option.hotel,
        inbound=PlanCandidate(title="L2", price=100, duration_minutes=400),
        total_price=100,
    )
    route = review_option(long_route, origin="北京", destination="上海")
    route_check = next(c for c in route.checks if c.dimension.value == "route")
    assert route_check.passed is False and "6 小时" in route_check.message


async def test_review_tool_execution() -> None:
    toolkit = Toolkit()
    register_review_tools(toolkit)
    ctx = ToolContext()
    ctx.state["preferences"] = {"seat": "靠窗"}
    result = await toolkit.execute(
        "review_itinerary",
        {
            "option": _full_option().model_dump(mode="json"),
            "origin": "北京",
            "destination": "上海",
            "budget_total": 5000,
            "departure_date": "2027-01-10",
            "return_date": "2027-01-12",
        },
        ctx,
    )
    assert result.ok is True
    assert '"passed": true' in result.content


async def _deps() -> tuple[Database, ToolDeps]:
    db = Database("sqlite+aiosqlite:///:memory:")
    await db.create_all()
    await seed_defaults(db)
    session = db.session_factory()
    return db, ToolDeps(session=session, user_id="u_001", settings=Settings(_env_file=None, environment="test"))


async def test_agent_factory_toolkits() -> None:
    db, deps = await _deps()
    try:
        factory = AgentFactory(
            settings=deps.settings, llm=ScriptedLLM(), bus=EventBus(), prompt_loader=PromptLoader("resources/prompts")
        )
        expected = {
            "itinerary_manage": {
                "create_travel_order",
                "submit_travel_order",
                "query_travel_policy",
                "get_my_profile",
                "ask_user",
            },
            "itinerary_plan": {"plan_itinerary", "query_travel_policy", "check_travel_policy", "ask_user"},
            "itinerary_review": {"review_itinerary", "check_travel_policy", "ask_user"},
            "booking": {"query_booking_records", "cancel_booking_record", "ask_user"},
            "info": {"query_weather", "query_travel_policy", "ask_user"},
            "reimbursement": {"create_reimbursement_draft", "ask_user"},
            "master": {"subAgent", "get_my_profile", "ask_user"},
        }
        for name, tools in expected.items():
            agent = factory.build(name, deps=deps, session_id="s1")
            assert tools <= set(agent.toolkit.names()), (name, agent.toolkit.names())
        assert len(AgentFactory.describe_agents()) == 7
        assert set(SUBAGENT_SPECS) == {
            "itinerary_manage",
            "itinerary_plan",
            "itinerary_review",
            "booking",
            "info",
            "reimbursement",
        }
    finally:
        await deps.session.close()
        await db.dispose()


async def test_master_delegates_to_subagent_with_shared_llm_queue() -> None:
    db, deps = await _deps()
    deps.bus = EventBus()
    try:
        llm = ScriptedLLM(
            [
                tool_call("c1", "subAgent", {"agent_name": "info", "input": "上海住宿标准是多少"}),
                tool_call("c2", "query_travel_policy", {"city": "上海"}),
                LLMResponse(content="上海一线城市住宿标准为 900 元/晚。"),
                LLMResponse(content="已为你查询：上海住宿标准为 900 元/晚。"),
            ]
        )
        factory = AgentFactory(
            settings=deps.settings, llm=llm, bus=deps.bus, prompt_loader=PromptLoader("resources/prompts")
        )
        master = factory.build("master", deps=deps, session_id="sess-m")
        queue = deps.bus.subscribe("sess-m")
        result = await master.run("我在上海住宿标准多少")

        assert "900" in result.text
        assert "subAgent" in result.tool_calls
        agents_seen = []
        while not queue.empty():
            event = queue.get_nowait()
            if event.type == "agent-switch":
                agents_seen.append(event.data["agent"])
        assert "info" in agents_seen
        # child emitted no direct user-facing message; only master did
        assert len(llm.calls) == 4
    finally:
        await deps.session.close()
        await db.dispose()


async def test_subagent_tool_call_creates_order_and_hitl_suspends() -> None:
    db, deps = await _deps()
    deps.bus = EventBus()
    session = deps.session
    await UserRepository(session).upsert_profile(
        UserProfile(user_id="u_001", base_city="北京", level="P7", chinese_name="张三")
    )
    try:
        llm = ScriptedLLM(
            [
                tool_call(
                    "c1",
                    "create_travel_order",
                    {
                        "departure_city": "北京",
                        "destination": "上海",
                        "departure_date": "2027-05-01",
                        "return_date": "2027-05-03",
                        "purpose": "客户拜访",
                    },
                ),
                LLMResponse(content="已创建差旅单草稿。"),
            ]
        )
        factory = AgentFactory(
            settings=deps.settings, llm=llm, bus=deps.bus, prompt_loader=PromptLoader("resources/prompts")
        )
        agent = factory.build("itinerary_manage", deps=deps, session_id="sess-o")
        result = await agent.run("帮我创建五一去上海的出差申请")
        assert "草稿" in result.text
        assert "create_travel_order" in result.tool_calls
        assert "TO" in result.messages[-2].content  # tool message content contains order id
        await session.commit()

        llm2 = ScriptedLLM(
            [
                tool_call(
                    "ask1", "ask_user", {"question": "请选择舱位", "kind": "select", "options": ["经济舱", "公务舱"]}
                )
            ]
        )
        agent2 = AgentFactory(
            settings=deps.settings, llm=llm2, bus=deps.bus, prompt_loader=PromptLoader("resources/prompts")
        ).build("itinerary_manage", deps=deps, session_id="sess-i")
        queue = deps.bus.subscribe("sess-i")
        suspended = await agent2.run("帮我订票")
        assert suspended.suspended is True
        events = []
        while not queue.empty():
            events.append(queue.get_nowait())
        assert any(e.type == "user_interaction" for e in events)
    finally:
        await session.close()
        await db.dispose()
