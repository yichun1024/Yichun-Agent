"""LLM adapter for DashScope OpenAI-compatible API (chat, streaming, embeddings)."""

from __future__ import annotations

import asyncio
import hashlib
import json
import math
from collections.abc import AsyncIterator
from typing import Any

import httpx

from gogo_travel.core.errors import AppError, ErrorCode
from gogo_travel.core.logging import get_logger
from gogo_travel.core.settings import Settings
from gogo_travel.domain.ports import LLMResponse, ToolCall

logger = get_logger(__name__)

RETRYABLE_STATUS = {408, 409, 429, 500, 502, 503, 504}


class LLMError(AppError):
    def __init__(self, message: str) -> None:
        super().__init__(message, code=ErrorCode.UPSTREAM, status_code=502)


class DashScopeLLMClient:
    """Thin async client for DashScope's OpenAI compatible endpoints."""

    def __init__(self, settings: Settings, client: httpx.AsyncClient | None = None) -> None:
        self.settings = settings
        self._client = client or httpx.AsyncClient(
            base_url=settings.llm_base_url.rstrip("/"), timeout=settings.llm_timeout_seconds
        )
        self._owns_client = client is None

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    def _headers(self) -> dict[str, str]:
        if not self.settings.dashscope_api_key:
            raise LLMError("未配置 GOGO_DASHSCOPE_API_KEY")
        return {"Authorization": f"Bearer {self.settings.dashscope_api_key}", "Content-Type": "application/json"}

    async def _post_json(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        attempts = self.settings.llm_max_retries + 1
        last_error: Exception | None = None
        for attempt in range(attempts):
            try:
                resp = await self._client.post(path, json=payload, headers=self._headers())
                if resp.status_code in RETRYABLE_STATUS:
                    last_error = LLMError(f"LLM upstream status {resp.status_code}")
                    if attempt < attempts - 1:
                        await asyncio.sleep(0.2 * (2**attempt))
                        continue
                    raise last_error
                if resp.status_code >= 400:
                    raise LLMError(f"LLM 请求失败: status={resp.status_code} body={resp.text[:200]}")
                return resp.json()  # type: ignore[no-any-return]
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last_error = exc
                if attempt < attempts - 1:
                    await asyncio.sleep(0.2 * (2**attempt))
                    continue
                raise LLMError(f"LLM 请求超时或网络错误: {exc}") from exc
        raise LLMError(f"LLM 请求失败: {last_error}")

    async def complete(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]] | None = None,
        model: str | None = None,
        temperature: float = 0.2,
    ) -> LLMResponse:
        payload: dict[str, Any] = {
            "model": model or self.settings.llm_model,
            "messages": messages,
            "temperature": temperature,
        }
        if tools:
            payload["tools"] = tools
        data = await self._post_json("/chat/completions", payload)
        choice = (data.get("choices") or [{}])[0]
        message = choice.get("message") or {}
        tool_calls: list[ToolCall] = []
        for raw in message.get("tool_calls") or []:
            fn = raw.get("function") or {}
            raw_args = fn.get("arguments") or "{}"
            try:
                args = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
            except json.JSONDecodeError:
                args = {"_raw": raw_args}
            tool_calls.append(ToolCall(id=str(raw.get("id", "")), name=str(fn.get("name", "")), arguments=args))
        usage = data.get("usage") or {}
        response = LLMResponse(
            content=message.get("content") or "",
            tool_calls=tool_calls,
            prompt_tokens=int(usage.get("prompt_tokens") or 0),
            completion_tokens=int(usage.get("completion_tokens") or 0),
            model=str(data.get("model") or payload["model"]),
            finish_reason=str(choice.get("finish_reason") or "stop"),
        )
        logger.info(
            "llm_usage",
            model=response.model,
            prompt_tokens=response.prompt_tokens,
            completion_tokens=response.completion_tokens,
            tool_calls=len(response.tool_calls),
        )
        return response

    async def stream(
        self,
        messages: list[dict[str, Any]],
        *,
        model: str | None = None,
        temperature: float = 0.2,
    ) -> AsyncIterator[str]:
        payload = {
            "model": model or self.settings.llm_model,
            "messages": messages,
            "temperature": temperature,
            "stream": True,
        }
        async with self._client.stream("POST", "/chat/completions", json=payload, headers=self._headers()) as resp:
            if resp.status_code >= 400:
                body = (await resp.aread()).decode("utf-8", errors="ignore")
                raise LLMError(f"LLM 流式请求失败: status={resp.status_code} body={body[:200]}")
            async for line in resp.aiter_lines():
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                try:
                    chunk = json.loads(data)
                except json.JSONDecodeError:
                    continue
                delta = ((chunk.get("choices") or [{}])[0].get("delta") or {}).get("content")
                if delta:
                    yield str(delta)

    async def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        batch_size = max(1, self.settings.embedding_batch_size)
        vectors: list[list[float]] = []
        for start in range(0, len(texts), batch_size):
            batch = texts[start : start + batch_size]
            data = await self._post_json(
                "/embeddings",
                {"model": self.settings.embedding_model, "input": batch, "dimensions": self.settings.embedding_dim},
            )
            items = sorted(data.get("data") or [], key=lambda item: item.get("index", 0))
            vectors.extend([list(item.get("embedding") or []) for item in items])
        return vectors


class HashEmbedder:
    """Deterministic offline embedder (hashed character trigrams) for tests and local fallback."""

    def __init__(self, dim: int = 128) -> None:
        self.dim = dim

    async def embed(self, texts: list[str]) -> list[list[float]]:
        return [self._embed_one(text) for text in texts]

    def _embed_one(self, text: str) -> list[float]:
        vec = [0.0] * self.dim
        normalized = "".join(text.lower().split())
        if not normalized:
            return vec
        for i in range(len(normalized)):
            token = normalized[i : i + 3] if i + 3 <= len(normalized) else normalized[i:]
            bucket = int(hashlib.md5(token.encode("utf-8")).hexdigest()[:8], 16) % self.dim
            vec[bucket] += 1.0
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]
