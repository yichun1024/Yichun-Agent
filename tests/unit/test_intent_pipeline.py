"""Tests for L1/L2/L3 intent recognition, query rewriting and the scheduling pipeline."""

from __future__ import annotations

import pytest

from gogo_travel.agent.intent.router import (
    IntentRecognitionRouter,
    LLMIntentMatcher,
    parse_intent_json,
)
from gogo_travel.agent.intent.rules import IntentRuleMatcher
from gogo_travel.agent.intent.vector import IntentVectorMatcher, cosine, load_seed_examples
from gogo_travel.agent.pipeline import AgentPipeline, QueryRewriter
from gogo_travel.domain.enums import AgentName, IntentCategory, IntentSource
from gogo_travel.domain.models import IntentItem, IntentResult
from gogo_travel.domain.ports import LLMResponse
from tests.fakes import ScriptedLLM


@pytest.mark.parametrize(
    ("query", "intent"),
    [
        ("帮我提交出差申请", IntentCategory.TRAVEL_ORDER),
        ("取消出差申请", IntentCategory.TRAVEL_ORDER),
        ("帮我做合规检查", IntentCategory.ITINERARY_REVIEW),
        ("帮我订机票", IntentCategory.BOOKING),
        ("预订一个酒店", IntentCategory.BOOKING),
        ("帮我规划一下行程", IntentCategory.ITINERARY_PLAN),
        ("上海天气怎么样", IntentCategory.INFO),
        ("去日本需要签证吗", IntentCategory.INFO),
        ("这笔差旅报销怎么弄", IntentCategory.REIMBURSEMENT),
    ],
)
def test_l1_rule_matcher_hits(query: str, intent: IntentCategory) -> None:
    result = IntentRuleMatcher().match(query)
    assert result.intents, query
    assert result.intents[0].intent == intent
    assert result.source == IntentSource.RULE.value
    assert result.intents[0].target_agent is not None


def test_l1_multi_intent_detection() -> None:
    result = IntentRuleMatcher().match("帮我规划行程，然后订酒店")
    categories = {item.intent for item in result.intents}
    assert {IntentCategory.ITINERARY_PLAN, IntentCategory.BOOKING} <= categories
    assert result.multi_intent is True
    assert result.intents[0].intent == IntentCategory.BOOKING  # higher priority first


def test_l1_no_hit_and_general_queries() -> None:
    matcher = IntentRuleMatcher()
    assert matcher.match("你好").intents == []
    assert matcher.match("那边还有位置吗").intents == []


def test_l2_seed_corpus_does_not_overlap_l1() -> None:
    examples = load_seed_examples()
    assert len(examples) >= 20
    rule = IntentRuleMatcher()
    for example in examples:
        hits = rule.match(str(example["query"])).intents
        assert hits == [], f"seed example overlaps L1 rules: {example['query']} -> {[h.intent for h in hits]}"
    categories = {e["intent"] for e in examples}
    assert {c.value for c in IntentCategory if c != IntentCategory.GENERAL} <= categories


async def test_l2_vector_matcher_matches_exact_seed() -> None:
    embedder = ScriptedLLM()
    matcher = IntentVectorMatcher(embedder, threshold=0.55)
    await matcher.build()
    assert matcher.size >= 20

    result = await matcher.match("帮我看看明天去北京还有没有航班")
    assert result.source == IntentSource.VECTOR.value
    assert result.intents[0].intent == IntentCategory.BOOKING
    assert result.intents[0].target_agent == AgentName.BOOKING
    assert result.intents[0].confidence == "high"

    unrelated = await matcher.match("qwertyuiop zxcvbnm")
    assert unrelated.intents == []


async def test_l2_vector_matcher_without_examples() -> None:
    matcher = IntentVectorMatcher(ScriptedLLM(), examples=[], threshold=0.5)
    result = await matcher.match("任意")
    assert result.intents == []
    assert cosine([1.0, 0.0], [0.0, 1.0]) == 0.0
    assert cosine([], []) == 0.0


def test_parse_intent_json_variants() -> None:
    assert (
        parse_intent_json('{"intents":[{"intent":"info","confidence":"high","confidence_score":0.95}]}')[0].intent
        == IntentCategory.INFO
    )
    fenced = '```json\n{"intents":[{"intent":"booking","target_agent":"booking"}]}\n```'
    parsed = parse_intent_json(fenced)
    assert parsed[0].intent == IntentCategory.BOOKING and parsed[0].target_agent == AgentName.BOOKING
    assert parse_intent_json("not json at all") == []
    fallback = parse_intent_json('{"intents":[{"intent":"unknown_intent","confidence":"weird"}]}')
    assert fallback[0].intent == IntentCategory.GENERAL
    assert fallback[0].confidence == "medium"


async def test_l3_llm_matcher_and_fallback() -> None:
    llm = ScriptedLLM(
        [LLMResponse(content='{"intents":[{"intent":"info","confidence":"high","confidence_score":0.9}]}')]
    )
    matcher = LLMIntentMatcher(llm)
    result = await matcher.match("随便问问")
    assert result.intents[0].intent == IntentCategory.INFO
    assert result.intents[0].target_agent == AgentName.INFO
    assert result.source == IntentSource.LLM.value

    broken = ScriptedLLM([LLMResponse(content="garbage")])
    fallback = await LLMIntentMatcher(broken).match("x")
    assert fallback.intents[0].intent == IntentCategory.GENERAL
    assert fallback.intents[0].confidence == "low"


class CountingVector:
    def __init__(self, result: IntentResult | None = None) -> None:
        self.calls = 0
        self.result = result

    async def match(self, query: str) -> IntentResult:
        self.calls += 1
        if self.result is None:
            return IntentResult(query=query, intents=[])
        return self.result.model_copy(update={"query": query, "source": IntentSource.VECTOR.value})


class CountingLLM:
    def __init__(self, result: IntentResult | None = None) -> None:
        self.calls = 0
        self.result = result

    async def match(self, query: str) -> IntentResult:
        self.calls += 1
        base = self.result or IntentResult(query=query, intents=[IntentItem(intent=IntentCategory.GENERAL)])
        return base.model_copy(update={"query": query, "source": IntentSource.LLM.value})


async def test_router_short_circuit_order() -> None:
    rule = IntentRuleMatcher()
    vector = CountingVector(
        IntentResult(
            query="x", intents=[IntentItem(intent=IntentCategory.INFO, confidence="high", target_agent=AgentName.INFO)]
        )
    )
    llm = CountingLLM()
    router = IntentRecognitionRouter(rule, vector, llm)  # type: ignore[arg-type]

    hit = await router.recognize("上海天气怎么样")
    assert hit.source == IntentSource.RULE.value
    assert vector.calls == 0 and llm.calls == 0

    vector_hit = await router.recognize("完全匹配不到规则的话")
    assert vector_hit.source == IntentSource.VECTOR.value
    assert vector.calls == 1 and llm.calls == 0

    vector.calls = 0
    vector.result = None
    llm_hit = await router.recognize("还是匹配不到")
    assert llm_hit.source == IntentSource.LLM.value
    assert llm.calls == 1


class StubRouter:
    def __init__(self, result: IntentResult) -> None:
        self.result = result
        self.calls: list[tuple[str, bool]] = []

    async def recognize(self, query: str, *, allow_llm: bool = True, fallback: bool = True) -> IntentResult:
        self.calls.append((query, allow_llm))
        return self.result.model_copy(update={"query": query})


class RecordingRewriter(QueryRewriter):
    def __init__(self, rewritten: str | None) -> None:
        super().__init__(ScriptedLLM())
        self.rewritten = rewritten
        self.calls: list[str] = []

    async def rewrite(self, query: str, history_text: str) -> str | None:
        self.calls.append(query)
        return self.rewritten


async def test_pipeline_l1_hit_skips_rewrite_and_defaults_to_master() -> None:
    router = IntentRecognitionRouter(IntentRuleMatcher())
    rewriter = RecordingRewriter("不应该被调用")
    pipeline = AgentPipeline(router=router, rewriter=rewriter, direct_dispatch_enabled=False)
    decision = await pipeline.decide("上海天气怎么样", history_text="用户昨天在北京")
    assert decision.rewritten is False
    assert rewriter.calls == []
    assert decision.direct is False
    assert decision.reason == "master_default"
    assert decision.intent.intents[0].target_agent == AgentName.INFO


async def test_pipeline_rewrite_on_l1_l2_miss_then_hits() -> None:
    router = IntentRecognitionRouter(IntentRuleMatcher())  # L1 only
    rewriter = RecordingRewriter("上海天气怎么样")
    pipeline = AgentPipeline(router=router, rewriter=rewriter, direct_dispatch_enabled=False)
    decision = await pipeline.decide("那边怎么样", history_text="用户：我明天去上海")
    assert rewriter.calls == ["那边怎么样"]
    assert decision.rewritten is True
    assert decision.intent.rewritten_query == "上海天气怎么样"
    assert decision.intent.intents[0].intent == IntentCategory.INFO
    assert decision.reason == "master_default"


async def test_pipeline_multi_intent_and_general() -> None:
    router = IntentRecognitionRouter(IntentRuleMatcher())
    pipeline = AgentPipeline(router=router)
    multi = await pipeline.decide("帮我规划行程，然后订酒店")
    assert multi.reason == "multi_intent_master"
    assert len(multi.plan) == 2 and multi.direct is False

    general = await pipeline.decide("你好呀")
    assert general.reason == "general_to_master"


async def test_pipeline_direct_dispatch_gate() -> None:
    router = IntentRecognitionRouter(IntentRuleMatcher())
    pipeline = AgentPipeline(router=router, direct_dispatch_enabled=True)

    # S0 + high confidence + no context hint -> direct
    direct = await pipeline.decide("上海天气怎么样")
    assert direct.direct is True
    assert direct.target_agent == AgentName.INFO
    assert direct.reason == "direct_dispatch_s0"

    # context-dependent wording must fall back to Master (design doc counterexample: 那儿天气)
    contextual = await pipeline.decide("那儿天气怎么样")
    assert contextual.direct is False
    assert contextual.reason == "context_dependent_query"

    # non-S0 agent is never direct
    booking = await pipeline.decide("帮我订机票")
    assert booking.direct is False
    assert booking.reason == "agent_not_dispatchable"


async def test_pipeline_low_confidence_falls_back() -> None:
    medium = IntentResult(
        query="q",
        intents=[
            IntentItem(
                intent=IntentCategory.INFO, confidence="medium", target_agent=AgentName.INFO, confidence_score=0.7
            )
        ],
    )
    pipeline = AgentPipeline(router=StubRouter(medium), direct_dispatch_enabled=True)  # type: ignore[arg-type]
    decision = await pipeline.decide("随便什么")
    assert decision.direct is False
    assert decision.reason == "low_confidence_master"


async def test_query_rewriter_handles_llm_output() -> None:
    llm = ScriptedLLM([LLMResponse(content='"上海明天天气怎么样"\n解释：补全了指代')])
    rewriter = QueryRewriter(llm)
    rewritten = await rewriter.rewrite("那儿天气呢", "用户：明天去上海")
    assert rewritten == "上海明天天气怎么样"

    broken = ScriptedLLM([])
    assert await QueryRewriter(broken).rewrite("x", "history") is None
    assert await QueryRewriter(ScriptedLLM()).rewrite("x", "   ") == "x"
