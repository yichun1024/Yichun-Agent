"""Wiring helpers for intent pipeline construction."""

from __future__ import annotations

from gogo_travel.agent.intent.router import IntentRecognitionRouter, LLMIntentMatcher
from gogo_travel.agent.intent.rules import IntentRuleMatcher
from gogo_travel.agent.intent.vector import IntentVectorMatcher
from gogo_travel.agent.pipeline import AgentPipeline, QueryRewriter
from gogo_travel.core.settings import Settings
from gogo_travel.domain.ports import LLMClient


def build_pipeline(
    settings: Settings,
    llm: LLMClient,
    *,
    direct_dispatch_enabled: bool | None = None,
) -> AgentPipeline:
    rule_matcher = IntentRuleMatcher()
    vector_matcher = IntentVectorMatcher(llm)  # type: ignore[arg-type]
    llm_matcher = LLMIntentMatcher(llm, model=settings.llm_fast_model)
    router = IntentRecognitionRouter(rule_matcher, vector_matcher, llm_matcher)
    rewriter = QueryRewriter(llm, model=settings.llm_fast_model)
    enabled = settings.direct_dispatch_enabled if direct_dispatch_enabled is None else direct_dispatch_enabled
    return AgentPipeline(router=router, rewriter=rewriter, direct_dispatch_enabled=enabled)
