"""Request-scoped context propagated through contextvars (Reactor TTL alternative)."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar, Token
from dataclasses import dataclass, field
from typing import Any

request_id_var: ContextVar[str] = ContextVar("gogo_request_id", default="")
session_id_var: ContextVar[str] = ContextVar("gogo_session_id", default="")
user_id_var: ContextVar[str] = ContextVar("gogo_user_id", default="")
request_meta_var: ContextVar[dict[str, Any] | None] = ContextVar("gogo_request_meta", default=None)


def new_request_id() -> str:
    import uuid

    return uuid.uuid4().hex


def get_request_id() -> str:
    return request_id_var.get()


def get_session_id() -> str:
    return session_id_var.get()


def get_user_id() -> str:
    return user_id_var.get()


def get_request_meta() -> dict[str, Any]:
    return request_meta_var.get() or {}


@dataclass
class ContextSnapshot:
    request_id: str = ""
    session_id: str = ""
    user_id: str = ""
    meta: dict[str, Any] = field(default_factory=dict)

    def restore(self) -> None:
        request_id_var.set(self.request_id)
        session_id_var.set(self.session_id)
        user_id_var.set(self.user_id)
        request_meta_var.set(self.meta)


@contextmanager
def bind_context(
    *,
    request_id: str | None = None,
    session_id: str | None = None,
    user_id: str | None = None,
    meta: dict[str, Any] | None = None,
) -> Iterator[None]:
    tokens: list[Token[Any]] = []
    if request_id is not None:
        tokens.append(request_id_var.set(request_id))
    if session_id is not None:
        tokens.append(session_id_var.set(session_id))
    if user_id is not None:
        tokens.append(user_id_var.set(user_id))
    if meta is not None:
        tokens.append(request_meta_var.set(meta))
    try:
        yield
    finally:
        for token in reversed(tokens):
            token.var.reset(token)


def snapshot() -> ContextSnapshot:
    return ContextSnapshot(
        request_id=request_id_var.get(),
        session_id=session_id_var.get(),
        user_id=user_id_var.get(),
        meta=dict(request_meta_var.get() or {}),
    )
