"""Unified response envelope: {code, message, data, request_id}."""

from __future__ import annotations

from typing import Any

from gogo_travel.core.context import get_request_id


def ok(data: Any = None, message: str = "success") -> dict[str, Any]:
    return {"code": 0, "message": message, "data": data, "request_id": get_request_id()}


def page(items: list[Any], total: int, page_num: int, page_size: int) -> dict[str, Any]:
    return {"items": items, "total": total, "page": page_num, "page_size": page_size}
