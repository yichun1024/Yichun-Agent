"""Prometheus metrics and ASGI middleware."""

from __future__ import annotations

import time
from typing import Any

from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest
from starlette.responses import Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

HTTP_REQUESTS = Counter(
    "gogo_http_requests_total",
    "Total HTTP requests processed",
    ["method", "path", "status"],
)
HTTP_LATENCY = Histogram(
    "gogo_http_request_duration_seconds",
    "HTTP request latency in seconds",
    ["method", "path"],
)
LLM_TOKENS = Counter(
    "gogo_llm_tokens_total",
    "LLM token usage",
    ["model", "kind"],
)
TOOL_CALLS = Counter(
    "gogo_tool_calls_total",
    "Tool executions by result",
    ["tool", "result"],
)


def inc_tool_call(tool: str, result: str) -> None:
    TOOL_CALLS.labels(tool=tool or "unknown", result=result).inc()


class RuntimeMetrics:
    """Small adapter exposing metric helpers to runtime components without hard imports."""

    def inc_llm_tokens(self, prompt_tokens: int, completion_tokens: int, model: str) -> None:
        inc_llm_tokens(prompt_tokens, completion_tokens, model)

    def inc_tool_call(self, tool: str, result: str) -> None:
        inc_tool_call(tool, result)


def inc_llm_tokens(prompt_tokens: int, completion_tokens: int, model: str) -> None:
    label = model or "unknown"
    if prompt_tokens:
        LLM_TOKENS.labels(model=label, kind="prompt").inc(prompt_tokens)
    if completion_tokens:
        LLM_TOKENS.labels(model=label, kind="completion").inc(completion_tokens)


def _normalize_path(path: str) -> str:
    """Reduce path cardinality: keep first two segments (controllers), collapse identifiers."""
    parts = [p for p in path.split("/") if p]
    if len(parts) >= 3 and (":" in path or any(c.isdigit() for c in parts[-1])):
        return "/" + "/".join(parts[:2]) + "/{param}"
    return path[:64]


class MetricsMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        started = time.perf_counter()
        status_holder: dict[str, Any] = {"status": 500}

        async def send_wrapper(message: Message) -> None:
            if message["type"] == "http.response.start":
                status_holder["status"] = int(message.get("status", 500))
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            path = _normalize_path(str(scope.get("path", "")))
            method = str(scope.get("method", "GET"))
            HTTP_REQUESTS.labels(method=method, path=path, status=str(status_holder["status"])).inc()
            HTTP_LATENCY.labels(method=method, path=path).observe(time.perf_counter() - started)


def metrics_response() -> Response:
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)
