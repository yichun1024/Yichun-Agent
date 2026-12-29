"""Tool protocol, registry and parameter validation."""

from __future__ import annotations

import inspect
import json
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from gogo_travel.core.errors import AppError
from gogo_travel.core.logging import get_logger

logger = get_logger(__name__)

ToolHandler = Callable[..., Awaitable[Any]]


@dataclass
class ToolResult:
    ok: bool
    content: str
    error: str | None = None
    data: Any = None

    @classmethod
    def success(cls, content: Any, data: Any = None) -> ToolResult:
        text = content if isinstance(content, str) else json.dumps(content, ensure_ascii=False, default=str)
        return cls(ok=True, content=text, data=data if data is not None else content)

    @classmethod
    def failure(cls, error: str) -> ToolResult:
        return cls(ok=False, content=f"工具执行失败: {error}", error=error)


@dataclass
class Tool:
    name: str
    description: str
    handler: ToolHandler
    parameters: dict[str, Any] = field(default_factory=lambda: {"type": "object", "properties": {}})
    group: str = "default"

    def schema(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {"name": self.name, "description": self.description, "parameters": self.parameters},
        }


def tool_schema(properties: dict[str, dict[str, Any]], required: list[str] | None = None) -> dict[str, Any]:
    return {"type": "object", "properties": properties, "required": required or []}


class ToolContext:
    """Minimal execution context passed to tool handlers (duck-typed to avoid runtime coupling)."""

    def __init__(
        self, *, session_id: str = "", user_id: str = "", agent_name: str = "", state: dict[str, Any] | None = None
    ) -> None:
        self.session_id = session_id
        self.user_id = user_id
        self.agent_name = agent_name
        self.state: dict[str, Any] = state if state is not None else {}


class Toolkit:
    def __init__(self, tools: list[Tool] | None = None) -> None:
        self._tools: dict[str, Tool] = {}
        for tool in tools or []:
            self.register(tool)

    def register(self, tool: Tool) -> None:
        if tool.name in self._tools:
            raise ValueError(f"duplicate tool: {tool.name}")
        self._tools[tool.name] = tool

    def add(
        self,
        name: str,
        description: str,
        handler: ToolHandler,
        *,
        properties: dict[str, dict[str, Any]] | None = None,
        required: list[str] | None = None,
        group: str = "default",
    ) -> None:
        self.register(
            Tool(
                name=name,
                description=description,
                handler=handler,
                parameters=tool_schema(properties or {}, required),
                group=group,
            )
        )

    def has(self, name: str) -> bool:
        return name in self._tools

    def remove(self, name: str) -> None:
        self._tools.pop(name, None)

    def names(self) -> list[str]:
        return list(self._tools.keys())

    def schemas(self) -> list[dict[str, Any]]:
        return [tool.schema() for tool in self._tools.values()]

    def validate(self, tool: Tool, arguments: dict[str, Any]) -> str | None:
        required = tool.parameters.get("required") or []
        missing = [key for key in required if key not in arguments or arguments[key] is None]
        if missing:
            return f"缺少必填参数: {', '.join(missing)}"
        allowed = set((tool.parameters.get("properties") or {}).keys())
        unknown = [key for key in arguments if allowed and key not in allowed]
        if unknown:
            return f"不支持的参数: {', '.join(unknown)}"
        return None

    async def execute(self, name: str, arguments: dict[str, Any], ctx: ToolContext | None = None) -> ToolResult:
        tool = self._tools.get(name)
        if tool is None:
            return ToolResult.failure(f"未知工具: {name}")
        error = self.validate(tool, arguments)
        if error:
            return ToolResult.failure(error)
        started = time.perf_counter()
        try:
            result = tool.handler(ctx, **arguments)
            if inspect.isawaitable(result):
                result = await result
        except AppError as exc:
            logger.warning("tool_app_error", tool=name, error=exc.message)
            return ToolResult.failure(exc.message)
        except Exception as exc:  # noqa: BLE001
            logger.exception("tool_failed", tool=name, error=str(exc))
            return ToolResult.failure(str(exc))
        elapsed = round((time.perf_counter() - started) * 1000, 2)
        logger.info("tool_executed", tool=name, elapsed_ms=elapsed)
        if isinstance(result, ToolResult):
            return result
        return ToolResult.success(result)
