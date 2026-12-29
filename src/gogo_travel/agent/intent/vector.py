"""L2 vector intent matcher backed by an embedding index over intent-seed.yml."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import yaml

from gogo_travel.core.logging import get_logger
from gogo_travel.domain.enums import AgentName, IntentCategory, IntentSource
from gogo_travel.domain.models import IntentItem, IntentResult
from gogo_travel.domain.ports import Embedder

logger = get_logger(__name__)

SEED_PATH = Path("resources/intent-seed.yml")
AGENT_BY_INTENT: dict[IntentCategory, AgentName | None] = {
    IntentCategory.INFO: AgentName.INFO,
    IntentCategory.TRAVEL_ORDER: AgentName.ITINERARY_MANAGE,
    IntentCategory.ITINERARY_PLAN: AgentName.ITINERARY_PLAN,
    IntentCategory.ITINERARY_REVIEW: AgentName.ITINERARY_REVIEW,
    IntentCategory.BOOKING: AgentName.BOOKING,
    IntentCategory.REIMBURSEMENT: AgentName.REIMBURSEMENT,
    IntentCategory.GENERAL: None,
}


def cosine(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b, strict=False))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


def load_seed_examples(path: Path | None = None) -> list[dict[str, Any]]:
    target = path or SEED_PATH
    if not target.exists():
        return []
    data = yaml.safe_load(target.read_text(encoding="utf-8")) or {}
    examples = data.get("seed_examples") or []
    return [e for e in examples if isinstance(e, dict) and e.get("query") and e.get("intent")]


class IntentVectorMatcher:
    def __init__(
        self,
        embedder: Embedder,
        *,
        examples: list[dict[str, Any]] | None = None,
        threshold: float = 0.55,
    ) -> None:
        self.embedder = embedder
        self.examples = examples if examples is not None else load_seed_examples()
        self.threshold = threshold
        self._vectors: list[list[float]] | None = None

    @property
    def size(self) -> int:
        return len(self.examples)

    async def build(self) -> None:
        if not self.examples:
            self._vectors = []
            return
        texts = [str(e["query"]) for e in self.examples]
        self._vectors = await self.embedder.embed(texts)
        logger.info("intent_vector_index_built", size=len(texts))

    async def match(self, query: str) -> IntentResult:
        if self._vectors is None:
            await self.build()
        if not self._vectors:
            return IntentResult(query=query, intents=[], source=IntentSource.VECTOR.value)
        query_vec = (await self.embedder.embed([query]))[0]
        scored = sorted(
            ((cosine(query_vec, vec), idx) for idx, vec in enumerate(self._vectors)),
            key=lambda pair: pair[0],
            reverse=True,
        )
        best_score, best_idx = scored[0]
        if best_score < self.threshold:
            return IntentResult(query=query, intents=[], source=IntentSource.VECTOR.value)
        example = self.examples[best_idx]
        try:
            intent = IntentCategory(str(example["intent"]))
        except ValueError:
            return IntentResult(query=query, intents=[], source=IntentSource.VECTOR.value)
        target_raw = example.get("target_agent")
        try:
            target = AgentName(str(target_raw)) if target_raw else AGENT_BY_INTENT.get(intent)
        except ValueError:
            target = AGENT_BY_INTENT.get(intent)
        confidence = "high" if best_score >= self.threshold + 0.15 else "medium"
        item = IntentItem(
            intent=intent, confidence=confidence, target_agent=target, confidence_score=round(best_score, 4)
        )
        return IntentResult(query=query, intents=[item], multi_intent=False, source=IntentSource.VECTOR.value)
