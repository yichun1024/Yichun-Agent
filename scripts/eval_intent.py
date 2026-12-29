"""Offline intent routing evaluation: L1 rule + L2 seed recall / accuracy on the bundled corpus."""

from __future__ import annotations

import asyncio
import json

from gogo_travel.agent.intent.rules import IntentRuleMatcher
from gogo_travel.agent.intent.vector import IntentVectorMatcher, load_seed_examples
from gogo_travel.domain.enums import IntentCategory
from gogo_travel.infrastructure.llm import HashEmbedder


async def evaluate() -> dict[str, object]:
    examples = load_seed_examples()
    rule_matcher = IntentRuleMatcher()
    vector_matcher = IntentVectorMatcher(HashEmbedder(dim=256), examples=examples, threshold=0.55)
    await vector_matcher.build()

    correct = 0
    l1_leaks = 0
    misses: list[str] = []
    for example in examples:
        expected = IntentCategory(str(example["intent"]))
        rule_result = rule_matcher.match(str(example["query"]))
        if rule_result.intents:
            l1_leaks += 1
        vector_result = await vector_matcher.match(str(example["query"]))
        predicted = vector_result.primary.intent if vector_result.primary else None
        if predicted == expected:
            correct += 1
        else:
            misses.append(str(example["query"]))

    accuracy = correct / len(examples) if examples else 0.0
    return {
        "total": len(examples),
        "correct": correct,
        "accuracy": round(accuracy, 4),
        "l1_leak_count": l1_leaks,
        "misses": misses,
    }


def main() -> None:
    report = asyncio.run(evaluate())
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
