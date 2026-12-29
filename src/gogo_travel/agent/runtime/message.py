"""Chat message model compatible with the OpenAI tool-calling format."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from typing import Any

from gogo_travel.domain.ports import ToolCall


@dataclass
class Msg:
    role: str  # system / user / assistant / tool
    content: str = ""
    name: str | None = None
    tool_calls: list[ToolCall] = field(default_factory=list)
    tool_call_id: str | None = None
    meta: dict[str, Any] = field(default_factory=dict)

    def to_openai(self) -> dict[str, Any]:
        if self.role == "assistant" and self.tool_calls:
            return {
                "role": "assistant",
                "content": self.content or "",
                "tool_calls": [
                    {
                        "id": tc.id,
                        "type": "function",
                        "function": {"name": tc.name, "arguments": json.dumps(tc.arguments, ensure_ascii=False)},
                    }
                    for tc in self.tool_calls
                ],
            }
        if self.role == "tool":
            return {"role": "tool", "tool_call_id": self.tool_call_id or "", "content": self.content}
        payload: dict[str, Any] = {"role": self.role, "content": self.content}
        if self.name and self.role != "user":
            payload["name"] = self.name
        return payload

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["tool_calls"] = [asdict(tc) for tc in self.tool_calls]
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Msg:
        calls = [
            ToolCall(id=str(tc.get("id", "")), name=str(tc.get("name", "")), arguments=dict(tc.get("arguments") or {}))
            for tc in data.get("tool_calls") or []
        ]
        return cls(
            role=str(data.get("role", "user")),
            content=str(data.get("content", "")),
            name=data.get("name"),
            tool_calls=calls,
            tool_call_id=data.get("tool_call_id"),
            meta=dict(data.get("meta") or {}),
        )


def trim_history(messages: list[Msg], max_messages: int = 40) -> list[Msg]:
    """Keep the latest messages while preserving assistant tool_call/tool result pairing."""
    if len(messages) <= max_messages:
        return list(messages)
    trimmed = messages[-max_messages:]
    while trimmed and trimmed[0].role in {"tool", "assistant"}:
        trimmed = trimmed[1:]
    return trimmed
