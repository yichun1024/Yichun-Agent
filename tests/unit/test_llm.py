"""LLM client tests using respx mocks (no real network)."""

from __future__ import annotations

import httpx
import pytest
import respx

from gogo_travel.core.settings import Settings
from gogo_travel.infrastructure.llm import DashScopeLLMClient, HashEmbedder, LLMError

BASE = "https://llm.test/v1"


def _settings(**overrides) -> Settings:
    return Settings(
        _env_file=None,
        dashscope_api_key="test-key",
        llm_base_url=BASE,
        llm_model="qwen-plus",
        llm_fast_model="qwen-turbo",
        embedding_dim=4,
        embedding_batch_size=2,
        llm_max_retries=1,
        **overrides,
    )


async def test_complete_with_tool_calls() -> None:
    with respx.mock(assert_all_called=True) as mock:
        mock.post(f"{BASE}/chat/completions").mock(
            return_value=httpx.Response(
                200,
                json={
                    "model": "qwen-plus",
                    "choices": [
                        {
                            "finish_reason": "tool_calls",
                            "message": {
                                "content": "",
                                "tool_calls": [
                                    {
                                        "id": "call_1",
                                        "type": "function",
                                        "function": {"name": "get_weather", "arguments": '{"city": "上海"}'},
                                    }
                                ],
                            },
                        }
                    ],
                    "usage": {"prompt_tokens": 12, "completion_tokens": 3},
                },
            )
        )
        client = DashScopeLLMClient(_settings())
        resp = await client.complete([{"role": "user", "content": "上海天气"}], tools=[{"type": "function"}])
        assert resp.tool_calls[0].name == "get_weather"
        assert resp.tool_calls[0].arguments == {"city": "上海"}
        assert resp.prompt_tokens == 12
        assert resp.finish_reason == "tool_calls"
        await client.aclose()


async def test_complete_retries_on_500_then_succeeds() -> None:
    with respx.mock(assert_all_called=True) as mock:
        mock.post(f"{BASE}/chat/completions").mock(
            side_effect=[
                httpx.Response(500, json={"error": "boom"}),
                httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]}),
            ]
        )
        client = DashScopeLLMClient(_settings())
        resp = await client.complete([{"role": "user", "content": "hi"}])
        assert resp.content == "ok"
        await client.aclose()


async def test_complete_gives_up_and_raises_upstream_error() -> None:
    with respx.mock() as mock:
        mock.post(f"{BASE}/chat/completions").mock(return_value=httpx.Response(500, json={}))
        client = DashScopeLLMClient(_settings(environment="test"))
        with pytest.raises(LLMError):
            await client.complete([{"role": "user", "content": "hi"}])
        await client.aclose()


async def test_complete_requires_api_key() -> None:
    client = DashScopeLLMClient(Settings(_env_file=None, dashscope_api_key=""))
    with pytest.raises(LLMError) as exc:
        await client.complete([{"role": "user", "content": "hi"}])
    assert "GOGO_DASHSCOPE_API_KEY" in exc.value.message
    await client.aclose()


async def test_stream_parses_sse_deltas() -> None:
    sse = b'data: {"choices":[{"delta":{"content":"\xe4\xbd\xa0"}}]}\n\ndata: {"choices":[{"delta":{"content":"\xe5\xa5\xbd"}}]}\n\ndata: [DONE]\n\n'
    with respx.mock(assert_all_called=True) as mock:
        mock.post(f"{BASE}/chat/completions").mock(return_value=httpx.Response(200, content=sse))
        client = DashScopeLLMClient(_settings())
        chunks = [chunk async for chunk in client.stream([{"role": "user", "content": "hi"}])]
        assert "".join(chunks) == "你好"
        await client.aclose()


async def test_embed_batches_and_orders() -> None:
    with respx.mock(assert_all_called=True) as mock:
        mock.post(f"{BASE}/embeddings").mock(
            side_effect=[
                httpx.Response(
                    200, json={"data": [{"index": 0, "embedding": [0.1, 0.2]}, {"index": 1, "embedding": [0.3, 0.4]}]}
                ),
                httpx.Response(200, json={"data": [{"index": 0, "embedding": [0.5, 0.6]}]}),
            ]
        )
        client = DashScopeLLMClient(_settings())
        vectors = await client.embed(["a", "b", "c"])
        assert vectors == [[0.1, 0.2], [0.3, 0.4], [0.5, 0.6]]
        await client.aclose()


async def test_hash_embedder_deterministic_and_normalized() -> None:
    embedder = HashEmbedder(dim=32)
    v1 = (await embedder.embed(["上海外滩", "上海外滩"]))[0]
    v2 = (await embedder.embed(["上海外滩"]))[0]
    assert v1 == v2
    assert len(v1) == 32
    assert abs(sum(x * x for x in v1) - 1.0) < 1e-6
    assert await embedder.embed([]) == []
