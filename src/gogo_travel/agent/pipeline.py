"""Query rewriting and the intent-driven scheduling pipeline (with direct-dispatch gate)."""

from __future__ import annotations

from dataclasses import dataclass, field

from gogo_travel.agent.intent.router import AGENT_BY_INTENT, IntentRecognitionRouter
from gogo_travel.core.logging import get_logger
from gogo_travel.domain.enums import AgentName, IntentCategory
from gogo_travel.domain.models import IntentItem, IntentResult
from gogo_travel.domain.ports import LLMClient

logger = get_logger(__name__)

# Agent statefulness levels (see design doc): S0 stateless, S1 session-aware, S2 context-heavy.
STATE_BY_AGENT: dict[AgentName, str] = {
    AgentName.INFO: "S0",
    AgentName.ITINERARY_REVIEW: "S1",
    AgentName.ITINERARY_PLAN: "S1",
    AgentName.ITINERARY_MANAGE: "S1",
    AgentName.BOOKING: "S2",
    AgentName.REIMBURSEMENT: "S2",
}
DIRECT_WHITELIST: set[AgentName] = {AgentName.INFO}
CONTEXT_DEPENDENT_HINTS: tuple[str, ...] = (
    "那儿",
    "那里",
    "这儿",
    "这里",
    "那个",
    "这个",
    "它",
    "他",
    "她",
    "上面",
    "刚才",
    "之前",
    "上一轮",
    "还是",
    "同样",
)

REWRITE_SYSTEM_PROMPT = """你是查询改写器。结合对话历史，把用户当前问题改写为独立、完整、指代明确的一句话。
要求：只输出改写后的问题本身，不要解释，不要加引号；如果当前问题已经完整，原样输出。"""


class QueryRewriter:
    def __init__(self, llm: LLMClient, *, model: str | None = None) -> None:
        self.llm = llm
        self.model = model

    async def rewrite(self, query: str, history_text: str) -> str | None:
        if not history_text.strip():
            return query
        try:
            response = await self.llm.complete(
                [
                    {"role": "system", "content": REWRITE_SYSTEM_PROMPT},
                    {"role": "user", "content": f"对话历史：\n{history_text}\n\n当前问题：{query}"},
                ],
                model=self.model,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("query_rewrite_failed", error=str(exc))
            return None
        first_line = response.content.strip().splitlines()[0].strip() if response.content.strip() else ""
        text = first_line.strip('"').strip("'").strip()
        if not text or len(text) > 500:
            return None
        return text


@dataclass
class RouteDecision:
    intent: IntentResult
    rewritten: bool = False
    target_agent: AgentName | None = None
    direct: bool = False
    reason: str = ""
    plan: list[IntentItem] = field(default_factory=list)


class AgentPipeline:
    """Layer 1/2 quick recognition -> conditional rewrite -> full recognition -> route decision."""

    def __init__(
        self,
        *,
        router: IntentRecognitionRouter,
        rewriter: QueryRewriter | None = None,
        direct_dispatch_enabled: bool = False,
    ) -> None:
        self.router = router
        self.rewriter = rewriter
        self.direct_dispatch_enabled = direct_dispatch_enabled

    async def decide(
        self,
        query: str,
        *,
        history_text: str = "",
        is_continuation: bool = False,
    ) -> RouteDecision:
        quick = await self.router.recognize(query, allow_llm=False, fallback=False)
        if quick.intents:
            return self._route(quick, original_query=query, rewritten=False)

        effective_query = query
        rewritten = False
        if self.rewriter is not None and history_text.strip() and not is_continuation:
            new_query = await self.rewriter.rewrite(query, history_text)
            if new_query and new_query != query:
                effective_query = new_query
                rewritten = True

        intent = await self.router.recognize(effective_query, allow_llm=True)
        if rewritten:
            intent.rewritten_query = effective_query
        return self._route(intent, original_query=query, rewritten=rewritten)

    def _route(self, intent: IntentResult, *, original_query: str, rewritten: bool) -> RouteDecision:
        items = intent.intents
        if not items or items[0].intent == IntentCategory.GENERAL:
            return RouteDecision(intent=intent, rewritten=rewritten, reason="general_to_master")

        if len(items) > 1 or intent.multi_intent:
            return RouteDecision(
                intent=intent, rewritten=rewritten, direct=False, reason="multi_intent_master", plan=list(items)
            )

        primary = items[0]
        target = primary.target_agent or AGENT_BY_INTENT.get(primary.intent)
        plan = [primary]

        if not self.direct_dispatch_enabled:
            return RouteDecision(intent=intent, rewritten=rewritten, direct=False, reason="master_default", plan=plan)
        if primary.confidence != "high":
            return RouteDecision(
                intent=intent, rewritten=rewritten, target_agent=target, reason="low_confidence_master", plan=plan
            )
        if target is None or target not in DIRECT_WHITELIST:
            return RouteDecision(
                intent=intent, rewritten=rewritten, target_agent=target, reason="agent_not_dispatchable", plan=plan
            )
        if STATE_BY_AGENT.get(target, "S2") != "S0":
            return RouteDecision(
                intent=intent, rewritten=rewritten, target_agent=target, reason="context_dependent_agent", plan=plan
            )
        if any(hint in original_query for hint in CONTEXT_DEPENDENT_HINTS):
            return RouteDecision(
                intent=intent, rewritten=rewritten, target_agent=target, reason="context_dependent_query", plan=plan
            )
        return RouteDecision(
            intent=intent, rewritten=rewritten, target_agent=target, direct=True, reason="direct_dispatch_s0", plan=plan
        )
