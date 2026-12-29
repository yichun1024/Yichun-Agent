"""Chunking, embedding and in-memory retrieval for RAG knowledge bases."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from gogo_travel.agent.intent.vector import cosine
from gogo_travel.core.logging import get_logger
from gogo_travel.domain.ports import Embedder

logger = get_logger(__name__)

KNOWLEDGE_BASES: dict[str, str] = {
    "attractions": "景点知识库（tourist_attraction.xlsx）",
    "corporate_travel_policy": "差旅政策知识库（business_travel_policy.docx）",
    "corporate_travel_guidelines": "差旅准则知识库（business_travel_guidelines.docx）",
}


def split_text(text: str, *, max_chars: int = 300, overlap: int = 50) -> list[str]:
    """Chinese-friendly splitting: prefer paragraph/sentence boundaries with overlap."""
    text = (text or "").strip()
    if not text:
        return []
    if len(text) <= max_chars:
        return [text]
    sentences: list[str] = []
    current = ""
    for ch in text:
        current += ch
        if ch in "。！？\n；;!?":
            sentences.append(current.strip())
            current = ""
    if current.strip():
        sentences.append(current.strip())

    chunks: list[str] = []
    buf = ""
    for sentence in sentences:
        if len(buf) + len(sentence) <= max_chars:
            buf += sentence if not buf or sentence.startswith("\n") else sentence
        else:
            if buf:
                chunks.append(buf.strip())
            if len(sentence) > max_chars:
                step = max(1, max_chars - overlap)
                for start in range(0, len(sentence), step):
                    piece = sentence[start : start + max_chars].strip()
                    if piece:
                        chunks.append(piece)
                buf = ""
            else:
                tail = buf[-overlap:] if overlap and buf else ""
                buf = tail + sentence
    if buf.strip():
        chunks.append(buf.strip())
    # de-duplicate consecutive identical chunks
    deduped: list[str] = []
    for chunk in chunks:
        if not deduped or deduped[-1] != chunk:
            deduped.append(chunk)
    return deduped


def _bigrams(text: str) -> set[str]:
    cleaned = "".join(ch for ch in text.lower() if not ch.isspace())
    return {cleaned[i : i + 2] for i in range(len(cleaned) - 1)} if len(cleaned) > 1 else {cleaned}


def lexical_overlap(query: str, content: str) -> float:
    q = _bigrams(query)
    if not q:
        return 0.0
    return len(q & _bigrams(content)) / len(q)


def hybrid_score(query: str, content: str, cosine_score: float) -> float:
    return round(0.4 * cosine_score + 0.6 * lexical_overlap(query, content), 4)


@dataclass
class KnowledgeChunk:
    chunk_id: str
    kb_name: str
    content: str
    embedding: list[float]
    meta: dict[str, Any] = field(default_factory=dict)


def _chunk_id(kb_name: str, content: str, index: int) -> str:
    digest = hashlib.sha1(f"{kb_name}:{index}:{content}".encode()).hexdigest()[:16]
    return f"{kb_name}_{digest}"


class KnowledgeBase:
    def __init__(self, embedder: Embedder) -> None:
        self.embedder = embedder
        self._chunks: dict[str, list[KnowledgeChunk]] = {}

    async def ingest(self, kb_name: str, documents: list[dict[str, Any]], *, max_chars: int = 300) -> int:
        added = 0
        texts: list[str] = []
        pending: list[tuple[KnowledgeChunk, str]] = []
        for doc in documents:
            content = str(doc.get("content", "")).strip()
            if not content:
                continue
            for piece in split_text(content, max_chars=max_chars):
                chunk = KnowledgeChunk(
                    chunk_id="", kb_name=kb_name, content=piece, embedding=[], meta=dict(doc.get("meta") or {})
                )
                pending.append((chunk, piece))
                texts.append(piece)
        if not texts:
            return 0
        vectors = await self.embedder.embed(texts)
        existing = {c.content for c in self._chunks.get(kb_name, [])}
        store = self._chunks.setdefault(kb_name, [])
        for (chunk, piece), vector in zip(pending, vectors, strict=True):
            if piece in existing:
                continue
            chunk.chunk_id = _chunk_id(kb_name, piece, len(store))
            chunk.embedding = vector
            store.append(chunk)
            existing.add(piece)
            added += 1
        logger.info("knowledge_ingested", kb=kb_name, added=added, total=len(store))
        return added

    def count(self, kb_name: str) -> int:
        return len(self._chunks.get(kb_name, []))

    def stats(self) -> dict[str, int]:
        return {kb: len(chunks) for kb, chunks in self._chunks.items()}

    async def retrieve(
        self, kb_name: str, query: str, *, top_k: int = 4, threshold: float = 0.05
    ) -> list[dict[str, Any]]:
        chunks = self._chunks.get(kb_name, [])
        if not chunks:
            return []
        query_vec = (await self.embedder.embed([query]))[0]
        scored = sorted(
            ((hybrid_score(query, c.content, cosine(query_vec, c.embedding)), c) for c in chunks),
            key=lambda pair: pair[0],
            reverse=True,
        )
        return [
            {"chunk_id": c.chunk_id, "content": c.content, "score": round(score, 4), "meta": c.meta}
            for score, c in scored[:top_k]
            if score >= threshold
        ]

    async def build_context(self, kb_name: str, query: str, *, top_k: int = 4) -> str:
        results = await self.retrieve(kb_name, query, top_k=top_k)
        if not results:
            return ""
        return "\n\n".join(f"[{i + 1}] {r['content']}" for i, r in enumerate(results))


async def load_bundled_knowledge(kb: KnowledgeBase, dataset_dir: str | Path) -> dict[str, int]:
    from gogo_travel.agent.knowledge.loaders import load_docx_documents, load_xlsx_documents

    root = Path(dataset_dir)
    report: dict[str, int] = {}
    xlsx = root / "tourist_attraction.xlsx"
    if xlsx.exists():
        report["attractions"] = await kb.ingest("attractions", load_xlsx_documents(xlsx))
    policy = root / "business_travel_policy.docx"
    if policy.exists():
        report["corporate_travel_policy"] = await kb.ingest("corporate_travel_policy", load_docx_documents(policy))
    guidelines = root / "business_travel_guidelines.docx"
    if guidelines.exists():
        report["corporate_travel_guidelines"] = await kb.ingest(
            "corporate_travel_guidelines", load_docx_documents(guidelines)
        )
    return report
