"""Minimal MCP streamable-HTTP JSON-RPC client with tool whitelist support."""

from __future__ import annotations

from typing import Any

import httpx

from gogo_travel.core.logging import get_logger

logger = get_logger(__name__)


class MCPError(RuntimeError):
    pass


class MCPHttpClient:
    """JSON-RPC over HTTP client. Supports tools/list and tools/call with timeout and graceful failure."""

    def __init__(
        self,
        endpoint: str,
        *,
        headers: dict[str, str] | None = None,
        timeout: float = 10.0,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.endpoint = endpoint
        self.headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            **(headers or {}),
        }
        self.timeout = timeout
        self._client = client
        self._counter = 0

    async def _post(self, payload: dict[str, Any]) -> dict[str, Any]:
        client = self._client or httpx.AsyncClient(timeout=self.timeout)
        try:
            resp = await client.post(self.endpoint, json=payload, headers=self.headers)
            resp.raise_for_status()
            data = resp.json()
        except httpx.HTTPError as exc:
            raise MCPError(f"MCP 请求失败: {exc}") from exc
        finally:
            if self._client is None:
                await client.aclose()
        if isinstance(data, dict) and data.get("error"):
            raise MCPError(f"MCP 错误: {data['error']}")
        return data if isinstance(data, dict) else {"result": data}

    async def rpc(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        self._counter += 1
        payload = {"jsonrpc": "2.0", "id": self._counter, "method": method, "params": params or {}}
        return await self._post(payload)

    async def list_tools(self) -> list[dict[str, Any]]:
        data = await self.rpc("tools/list")
        tools = (data.get("result") or {}).get("tools") or []
        return [t for t in tools if isinstance(t, dict)]

    async def call_tool(self, name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
        data = await self.rpc("tools/call", {"name": name, "arguments": arguments or {}})
        result = data.get("result")
        return result if isinstance(result, dict) else {"content": result}

    async def safe_list_tools(self, whitelist: list[str] | None = None) -> list[dict[str, Any]]:
        try:
            tools = await self.list_tools()
        except Exception as exc:  # noqa: BLE001
            logger.warning("mcp_list_tools_failed", error=str(exc), endpoint=self.endpoint)
            return []
        if whitelist:
            allowed = set(whitelist)
            tools = [t for t in tools if str(t.get("name")) in allowed]
        return tools


def filter_tool_names(tools: list[dict[str, Any]], whitelist: list[str] | None) -> list[str]:
    if not whitelist:
        return [str(t.get("name")) for t in tools if t.get("name")]
    allowed = set(whitelist)
    return [str(t.get("name")) for t in tools if t.get("name") in allowed]
