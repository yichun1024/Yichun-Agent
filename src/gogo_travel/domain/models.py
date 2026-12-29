"""Domain value objects and entity models (framework independent)."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from gogo_travel.domain.enums import (
    AgentName,
    ApprovalStatus,
    BookingStatus,
    BookingType,
    IntentCategory,
    OrderStatus,
    ReviewDimension,
    Role,
    Severity,
)


class UserAccount(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int | None = None
    user_id: str
    username: str
    password_hash: str = ""
    real_name: str | None = None
    role: Role = Role.USER


class UserProfile(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    user_id: str
    base_city: str | None = None
    level: str | None = None
    name_pinyin: str | None = None
    email: str | None = None
    chinese_name: str | None = None
    id_type: int | None = None
    id_number: str | None = None
    phone: str | None = None
    gender: str | None = None


class TravelOrder(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    order_id: str
    user_id: str
    destination: str | None = None
    departure_city: str | None = None
    departure_date: str | None = None
    return_date: str | None = None
    purpose: str | None = None
    status: OrderStatus = OrderStatus.DRAFT
    approval_id: str | None = None
    plan_html_url: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


class ApprovalRecord(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    process_instance_id: str
    user_id: str
    title: str | None = None
    status: ApprovalStatus = ApprovalStatus.PENDING
    approval_form: dict[str, Any] | None = None
    remark: str | None = None
    submit_time: datetime | None = None
    update_time: datetime | None = None
    order_id: str | None = None


class BookingRecord(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    booking_id: str
    user_id: str
    conversation_id: str | None = None
    travel_order_id: str | None = None
    biz_type: BookingType = BookingType.FLIGHT
    platform: str = "tuniu"
    external_order_no: str | None = None
    status: BookingStatus = BookingStatus.CREATED
    title: str | None = None
    total_amount: float | None = None
    currency: str = "CNY"
    contact_name: str | None = None
    contact_phone: str | None = None
    start_time: datetime | None = None
    end_time: datetime | None = None
    booked_at: datetime | None = None


class PolicyRule(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int | None = None
    level_min: int
    level_max: int
    city_tier: str
    flight_class: str | None = None
    train_seat_class: str | None = None
    hotel_limit: float = 0
    hotel_star_limit: int = 4
    daily_meal_limit: float = 0
    daily_transport_limit: float = 0
    approval_threshold: float = 0
    advance_booking_days: int = 3


class PolicyViolation(BaseModel):
    rule: str
    message: str
    severity: Severity = Severity.MEDIUM
    actual: Any = None
    limit: Any = None


class PolicyCheckResult(BaseModel):
    allowed: bool = True
    level: str | None = None
    city: str | None = None
    city_tier: str | None = None
    violations: list[PolicyViolation] = Field(default_factory=list)
    rule: PolicyRule | None = None


class OrderConflict(BaseModel):
    severity: Severity
    conflict_type: str
    message: str
    related_order_id: str | None = None


class IntentItem(BaseModel):
    intent: IntentCategory
    confidence: str = "medium"  # high / medium / low
    target_agent: AgentName | None = None
    slots: dict[str, Any] = Field(default_factory=dict)
    confidence_score: float = 0.5


class IntentResult(BaseModel):
    query: str
    intents: list[IntentItem] = Field(default_factory=list)
    multi_intent: bool = False
    source: str = "RULE"
    rewritten_query: str | None = None
    latency_ms: float = 0.0

    @property
    def primary(self) -> IntentItem | None:
        return self.intents[0] if self.intents else None


class ReviewCheck(BaseModel):
    dimension: ReviewDimension
    passed: bool
    score: float
    message: str
    severity: Severity = Severity.LOW


class ReviewReport(BaseModel):
    checks: list[ReviewCheck] = Field(default_factory=list)
    passed: bool = True
    score: float = 0.0
    summary: str = ""

    @property
    def failed_checks(self) -> list[ReviewCheck]:
        return [c for c in self.checks if not c.passed]


class PlanCandidate(BaseModel):
    """A normalized transport/hotel candidate from search results."""

    kind: str = "flight"  # flight / train / hotel
    title: str
    price: float
    depart_time: datetime | None = None
    arrive_time: datetime | None = None
    duration_minutes: int | None = None
    provider: str = "tuniu"
    attributes: dict[str, Any] = Field(default_factory=dict)


class ItineraryOption(BaseModel):
    label: str = ""  # 经济 / 舒适 / 时效 / 均衡
    outbound: PlanCandidate | None = None
    hotel: PlanCandidate | None = None
    inbound: PlanCandidate | None = None
    total_price: float = 0.0
    score: float = 0.0
    policy_pass: bool = True
    reasons: list[str] = Field(default_factory=list)


class TravelPlanRequest(BaseModel):
    origin: str
    destination: str
    departure_date: date
    return_date: date
    hotel_nights: int = 2
    budget_total: float | None = None


class PendingInteraction(BaseModel):
    interaction_id: str
    session_id: str
    kind: str  # text/select/multi_select/confirm/form/date/number
    question: str
    options: list[str] = Field(default_factory=list)
    answered: bool = False
    answer: Any = None
