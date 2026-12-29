"""Knowledge retrieval tools exposed to the Info agent (AGENTIC RAG mode)."""

from __future__ import annotations

from typing import Any

from gogo_travel.agent.knowledge.service import KnowledgeBase
from gogo_travel.agent.runtime.toolkit import ToolContext, Toolkit


def register_knowledge_tools(toolkit: Toolkit, kb: KnowledgeBase | None) -> None:
    async def _search(kb_name: str, query: str, top_k: int = 4) -> dict[str, Any]:
        if kb is None:
            return {"results": [], "message": "知识库未初始化"}
        results = await kb.retrieve(kb_name, query, top_k=top_k)
        if not results:
            return {"results": [], "message": "知识库中未找到相关内容"}
        return {"results": results}

    async def search_attractions(ctx: ToolContext, query: str, top_k: int = 4) -> dict[str, Any]:
        return await _search("attractions", query, top_k)

    async def search_travel_policy(ctx: ToolContext, query: str, top_k: int = 4) -> dict[str, Any]:
        return await _search("corporate_travel_policy", query, top_k)

    async def search_travel_guidelines(ctx: ToolContext, query: str, top_k: int = 4) -> dict[str, Any]:
        return await _search("corporate_travel_guidelines", query, top_k)

    common = {
        "query": {"type": "string"},
        "top_k": {"type": "integer"},
    }
    toolkit.add(
        "search_attractions",
        "检索景点知识库（城市景点、门票、开放时间、推荐理由）",
        search_attractions,
        properties=common,
        required=["query"],
        group="knowledge",
    )
    toolkit.add(
        "search_travel_policy",
        "语义检索差旅政策知识库（政策条款、报销规定、例外说明）",
        search_travel_policy,
        properties=common,
        required=["query"],
        group="knowledge",
    )
    toolkit.add(
        "search_travel_guidelines",
        "语义检索差旅准则知识库（出行注意事项、安全与行为准则）",
        search_travel_guidelines,
        properties=common,
        required=["query"],
        group="knowledge",
    )
