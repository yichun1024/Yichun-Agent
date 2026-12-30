"""Tool protocol, registry, parameter validation and circuit-breaker protection."""

from __future__ import annotations

import inspect
import json
import time
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass, field
from typing import Any

from gogo_travel.core.errors import AppError
from gogo_travel.core.logging import get_logger

logger = get_logger(__name__)

ToolHandler = Callable[..., Awaitable[Any]]
CIRCUIT_OPEN_MESSAGE = "工具 {name} 暂时不可用（熔断保护中），请稍后重试或换一种方式"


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
    def __init__(
        self,
        tools: list[Tool] | None = None,
        *,
        breaker_registry: Any | None = None,
        monitored_tools: Iterable[str] | None = None,
        metrics: Any | None = None,
    ) -> None:
        self._tools: dict[str, Tool] = {}
        for tool in tools or []:
            self.register(tool)
        self._breaker_registry = breaker_registry
        # ``None`` monitors every tool; an explicit collection restricts protection to listed tools.
        self._monitored: set[str] | None = set(monitored_tools) if monitored_tools is not None else None
        self._metrics = metrics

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

    def breaker_status(self) -> dict[str, str]:
        if self._breaker_registry is None:
            return {}
        return dict(self._breaker_registry.status())

    def _breaker_for(self, name: str) -> Any | None:
        if self._breaker_registry is None:
            return None
        if self._monitored is not None and name not in self._monitored:
            return None
        return self._breaker_registry.get(name)

    def _record_metric(self, name: str, outcome: str) -> None:
        if self._metrics is not None and hasattr(self._metrics, "inc_tool_call"):
            self._metrics.inc_tool_call(name, outcome)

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
        breaker = self._breaker_for(name)
        if breaker is not None and not breaker.allow():
            self._record_metric(name, "blocked")
            logger.warning("tool_circuit_open", tool=name, state=breaker.state.value)
            return ToolResult.failure(CIRCUIT_OPEN_MESSAGE.format(name=name))
        error = self.validate(tool, arguments)
        if error:
            self._record_metric(name, "error")
            return ToolResult.failure(error)
        started = time.perf_counter()
        try:
            raw = tool.handler(ctx, **arguments)
            if inspect.isawaitable(raw):
                raw = await raw
            result = raw if isinstance(raw, ToolResult) else ToolResult.success(raw)
        except AppError as exc:
            logger.warning("tool_app_error", tool=name, error=exc.message)
            result = ToolResult.failure(exc.message)
        except Exception as exc:  # noqa: BLE001
            logger.exception("tool_failed", tool=name, error=str(exc))
            result = ToolResult.failure(str(exc))
        elapsed = round((time.perf_counter() - started) * 1000, 2)
        if breaker is not None:
            if result.ok:
                breaker.record_success()
            else:
                breaker.record_failure()
        self._record_metric(name, "ok" if result.ok else "error")
        logger.info("tool_executed", tool=name, elapsed_ms=elapsed, ok=result.ok)
        return result
