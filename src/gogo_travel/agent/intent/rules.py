"""L1 rule-based intent matcher: keyword and regex rules with <50ms latency."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from gogo_travel.domain.enums import AgentName, IntentCategory, IntentSource
from gogo_travel.domain.models import IntentItem, IntentResult


@dataclass(frozen=True)
class IntentRule:
    intent: IntentCategory
    target_agent: AgentName | None
    keywords: tuple[str, ...] = ()
    patterns: tuple[str, ...] = ()
    priority: int = 0
    score: float = 0.8
    extra: dict = field(default_factory=dict)


DEFAULT_RULES: tuple[IntentRule, ...] = (
    IntentRule(
        intent=IntentCategory.TRAVEL_ORDER,
        target_agent=AgentName.ITINERARY_MANAGE,
        keywords=(
            "出差申请",
            "差旅单",
            "提交审批",
            "申请出差",
            "取消出差",
            "我的差旅",
            "出差记录",
            "差旅申请",
            "出差单",
            "走审批",
        ),
        patterns=(r"(申请|提交|新建|创建).{0,6}(差旅|出差)", r"(取消|撤销|撤回).{0,6}(差旅单|出差单|出差申请)"),
        priority=40,
    ),
    IntentRule(
        intent=IntentCategory.ITINERARY_REVIEW,
        target_agent=AgentName.ITINERARY_REVIEW,
        keywords=("审核行程", "行程审核", "检查行程", "审核一下", "复核行程", "合规检查", "看看合规"),
        patterns=(r"(审核|检查|复核).{0,6}(行程|方案)",),
        priority=35,
    ),
    IntentRule(
        intent=IntentCategory.REIMBURSEMENT,
        target_agent=AgentName.REIMBURSEMENT,
        keywords=("报销", "发票", "开票", "报销单", "差旅报销"),
        patterns=(r"(发票|报销).{0,8}(识别|生成|申请|提交)",),
        priority=35,
    ),
    IntentRule(
        intent=IntentCategory.BOOKING,
        target_agent=AgentName.BOOKING,
        keywords=(
            "订机票",
            "订酒店",
            "预订",
            "下单",
            "取消预订",
            "取消订单",
            "买票",
            "订火车",
            "出票",
            "订一张",
            "订个酒店",
            "订间",
        ),
        patterns=(r"(订|预订|买).{0,10}(机票|酒店|火车票|高铁|房间|门票)", r"(取消).{0,10}(预订|订单|机票|酒店)"),
        priority=30,
    ),
    IntentRule(
        intent=IntentCategory.ITINERARY_PLAN,
        target_agent=AgentName.ITINERARY_PLAN,
        keywords=("规划", "行程", "怎么安排", "路线", "攻略", "旅游", "玩几天", "排一下"),
        patterns=(
            r"(去|到).{0,12}(出差|旅游|玩).{0,10}(怎么|如何|安排|规划)",
            r"(帮我|给我).{0,6}(安排|规划|排).{0,8}(行程|路线)",
        ),
        priority=20,
    ),
    IntentRule(
        intent=IntentCategory.INFO,
        target_agent=AgentName.INFO,
        keywords=(
            "天气",
            "气温",
            "温度",
            "下雨",
            "下雪",
            "住宿标准",
            "差旅政策",
            "差旅标准",
            "签证",
            "景点",
            "标准是多少",
            "新闻",
            "限行",
        ),
        patterns=(r"(天气|气温|温度).{0,8}(怎么样|如何|多少|预报)", r"(住宿|酒店|餐补|交通).{0,6}(标准|限额)"),
        priority=10,
    ),
)

AGENT_BY_INTENT: dict[IntentCategory, AgentName | None] = {
    IntentCategory.INFO: AgentName.INFO,
    IntentCategory.TRAVEL_ORDER: AgentName.ITINERARY_MANAGE,
    IntentCategory.ITINERARY_PLAN: AgentName.ITINERARY_PLAN,
    IntentCategory.ITINERARY_REVIEW: AgentName.ITINERARY_REVIEW,
    IntentCategory.BOOKING: AgentName.BOOKING,
    IntentCategory.REIMBURSEMENT: AgentName.REIMBURSEMENT,
    IntentCategory.GENERAL: None,
}


class IntentRuleMatcher:
    def __init__(self, rules: tuple[IntentRule, ...] | list[IntentRule] | None = None) -> None:
        self.rules: list[IntentRule] = sorted(rules or DEFAULT_RULES, key=lambda r: r.priority, reverse=True)

    def match(self, query: str, *, source: IntentSource = IntentSource.RULE) -> IntentResult:
        text = (query or "").strip()
        hits: list[tuple[IntentRule, float]] = []
        for rule in self.rules:
            matched_keyword = [kw for kw in rule.keywords if kw in text]
            matched_pattern = [p for p in rule.patterns if re.search(p, text)]
            if not matched_keyword and not matched_pattern:
                continue
            score = 0.9 if matched_pattern else rule.score
            if matched_keyword and matched_pattern:
                score = 0.95
            hits.append((rule, score))
        if not hits:
            return IntentResult(query=query, intents=[], multi_intent=False, source=source.value)
        # Keep highest priority per intent
        best_by_intent: dict[IntentCategory, tuple[IntentRule, float]] = {}
        for rule, score in hits:
            if rule.intent not in best_by_intent or score > best_by_intent[rule.intent][1]:
                best_by_intent[rule.intent] = (rule, score)
        ordered = sorted(best_by_intent.items(), key=lambda kv: (kv[1][0].priority, kv[1][1]), reverse=True)
        items = [
            IntentItem(
                intent=intent,
                confidence="high" if score >= 0.9 else "medium",
                target_agent=rule.target_agent,
                confidence_score=score,
            )
            for intent, (rule, score) in ordered
        ]
        return IntentResult(
            query=query,
            intents=items,
            multi_intent=len(items) > 1,
            source=source.value,
        )
