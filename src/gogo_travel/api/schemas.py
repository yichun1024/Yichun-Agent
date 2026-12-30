"""API request/response schemas."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)


class OrderCreateRequest(BaseModel):
    destination: str | None = None
    departure_city: str | None = None
    departure_date: str | None = None
    return_date: str | None = None
    purpose: str | None = None


class OrderUpdateRequest(BaseModel):
    destination: str | None = None
    departure_city: str | None = None
    departure_date: str | None = None
    return_date: str | None = None
    purpose: str | None = None


class ApprovalDecisionRequest(BaseModel):
    decision: str = Field(pattern="^(APPROVED|REJECTED)$")
    remark: str | None = None


class DingTalkCallbackRequest(BaseModel):
    event_id: str | None = None
    process_instance_id: str
    decision: str = Field(pattern="^(APPROVED|REJECTED)$")
    remark: str | None = None


class ConversationRenameRequest(BaseModel):
    title: str = Field(min_length=1, max_length=256)


class FeedbackRequest(BaseModel):
    feedback: str = Field(pattern="^(LIKE|DISLIKE)$")


class PreferencesRequest(BaseModel):
    preferences: dict[str, str] = Field(default_factory=dict)


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    stream: bool = True


class ChatRespondRequest(BaseModel):
    session_id: str
    interaction_id: str
    answer: Any = None


class MemoryCreateRequest(BaseModel):
    content: str = Field(min_length=2, max_length=500)
    category: str = Field(default="fact", pattern="^(preference|profile|constraint|fact)$")
