"""L3 LLM fallback intent recognition and the layered router."""

from __future__ import annotations

import json
import re
import time
from typing import Any

from gogo_travel.core.logging import get_logger
from gogo_travel.domain.enums import AgentName, IntentCategory, IntentSource
from gogo_travel.domain.models import IntentItem, IntentResult
from gogo_travel.domain.ports import LLMClient

logger = get_logger(__name__)

INTENT_SYSTEM_PROMPT = """你是差旅助手的意图识别器。根据用户消息识别意图，只输出 JSON，不要输出其它内容。
可选 intent: info, travel_order, itinerary_plan, itinerary_review, booking, reimbursement, general
可选 target_agent: info, itinerary_manage, itinerary_plan, itinerary_review, booking, reimbursement
输出格式: {"intents": [{"intent": "info", "target_agent": "info", "confidence": "high", "confidence_score": 0.9}]}
多意图时在 intents 中按执行顺序列出多个元素；无法判断时输出 general。"""

AGENT_BY_INTENT: dict[IntentCategory, AgentName | None] = {
    IntentCategory.INFO: AgentName.INFO,
    IntentCategory.TRAVEL_ORDER: AgentName.ITINERARY_MANAGE,
    IntentCategory.ITINERARY_PLAN: AgentName.ITINERARY_PLAN,
    IntentCategory.ITINERARY_REVIEW: AgentName.ITINERARY_REVIEW,
    IntentCategory.BOOKING: AgentName.BOOKING,
    IntentCategory.REIMBURSEMENT: AgentName.REIMBURSEMENT,
    IntentCategory.GENERAL: None,
}


def parse_intent_json(text: str) -> list[IntentItem]:
    raw = (text or "").strip()
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.IGNORECASE | re.DOTALL)
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", raw, flags=re.DOTALL)
        if not match:
            return []
        try:
            data = json.loads(match.group(0))
        except json.JSONDecodeError:
            return []
    entries: list[Any] = []
    if isinstance(data, dict):
        if isinstance(data.get("intents"), list):
            entries = data["intents"]
        elif data.get("intent"):
            entries = [data]
    try:
        items: list[IntentItem] = []
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            try:
                intent = IntentCategory(str(entry.get("intent", "general")))
            except ValueError:
                intent = IntentCategory.GENERAL
            target_raw = entry.get("target_agent")
            try:
                target: AgentName | None = AgentName(str(target_raw)) if target_raw else AGENT_BY_INTENT.get(intent)
            except ValueError:
                target = AGENT_BY_INTENT.get(intent)
            confidence = str(entry.get("confidence", "medium"))
            if confidence not in {"high", "medium", "low"}:
                confidence = "medium"
            try:
                score = float(entry.get("confidence_score", 0.5))
            except (TypeError, ValueError):
                score = 0.5
            items.append(
                IntentItem(
                    intent=intent,
                    confidence=confidence,
                    target_agent=target,
                    confidence_score=max(0.0, min(1.0, score)),
                )
            )
        return items
    except TypeError:
        return []


class LLMIntentMatcher:
    def __init__(self, llm: LLMClient, *, model: str | None = None) -> None:
        self.llm = llm
        self.model = model

    async def match(self, query: str) -> IntentResult:
        try:
            response = await self.llm.complete(
                [
                    {"role": "system", "content": INTENT_SYSTEM_PROMPT},
                    {"role": "user", "content": query},
                ],
                model=self.model,
            )
            items = parse_intent_json(response.content)
        except Exception as exc:  # noqa: BLE001
            logger.warning("llm_intent_failed", error=str(exc))
            items = []
        if not items:
            items = [IntentItem(intent=IntentCategory.GENERAL, confidence="low", confidence_score=0.2)]
        # Ensure non-general intent carries an agent target
        normalized: list[IntentItem] = []
        for item in items:
            target = item.target_agent or AGENT_BY_INTENT.get(item.intent)
            normalized.append(item.model_copy(update={"target_agent": target}))
        return IntentResult(
            query=query,
            intents=normalized,
            multi_intent=len(normalized) > 1,
            source=IntentSource.LLM.value,
        )


class IntentRecognitionRouter:
    """L1 rules -> L2 vectors -> L3 LLM, short-circuiting on first hit."""

    def __init__(
        self,
        rule_matcher: Any,
        vector_matcher: Any | None = None,
        llm_matcher: LLMIntentMatcher | None = None,
    ) -> None:
        self.rule_matcher = rule_matcher
        self.vector_matcher = vector_matcher
        self.llm_matcher = llm_matcher

    async def recognize(self, query: str, *, allow_llm: bool = True, fallback: bool = True) -> IntentResult:
        started = time.perf_counter()
        result = self.rule_matcher.match(query)
        if not result.intents and self.vector_matcher is not None:
            try:
                result = await self.vector_matcher.match(query)
            except Exception as exc:  # noqa: BLE001
                logger.warning("vector_intent_failed", error=str(exc))
                result = IntentResult(query=query, intents=[], source=IntentSource.VECTOR.value)
        if not result.intents and allow_llm and self.llm_matcher is not None:
            result = await self.llm_matcher.match(query)
        if not result.intents and fallback:
            result = IntentResult(
                query=query,
                intents=[IntentItem(intent=IntentCategory.GENERAL, confidence="low", confidence_score=0.1)],
                multi_intent=False,
                source=IntentSource.FALLBACK.value,
            )
        result.latency_ms = round((time.perf_counter() - started) * 1000, 2)
        return result
