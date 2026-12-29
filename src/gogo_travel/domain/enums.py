"""Domain enumerations shared across layers."""

from __future__ import annotations

from enum import StrEnum


class Role(StrEnum):
    USER = "USER"
    ADMIN = "ADMIN"


class OrderStatus(StrEnum):
    DRAFT = "DRAFT"
    SUBMITTED = "SUBMITTED"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    COMPLETED = "COMPLETED"
    CANCELLED = "CANCELLED"


class ApprovalStatus(StrEnum):
    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    CANCELLED = "CANCELLED"


class BookingType(StrEnum):
    FLIGHT = "FLIGHT"
    HOTEL = "HOTEL"
    TRAIN = "TRAIN"
    TICKET = "TICKET"
    CRUISE = "CRUISE"
    VACATION = "VACATION"


class BookingStatus(StrEnum):
    CREATED = "CREATED"
    PENDING_PAYMENT = "PENDING_PAYMENT"
    PAID = "PAID"
    CONFIRMED = "CONFIRMED"
    COMPLETED = "COMPLETED"
    CANCELLED = "CANCELLED"
    REFUNDED = "REFUNDED"
    FAILED = "FAILED"


class IntentCategory(StrEnum):
    INFO = "info"
    TRAVEL_ORDER = "travel_order"
    ITINERARY_PLAN = "itinerary_plan"
    ITINERARY_REVIEW = "itinerary_review"
    BOOKING = "booking"
    REIMBURSEMENT = "reimbursement"
    GENERAL = "general"


class AgentName(StrEnum):
    MASTER = "master"
    QUERY_REWRITING = "query_rewriting"
    ITINERARY_MANAGE = "itinerary_manage"
    ITINERARY_PLAN = "itinerary_plan"
    ITINERARY_REVIEW = "itinerary_review"
    BOOKING = "booking"
    INFO = "info"
    REIMBURSEMENT = "reimbursement"


class ReviewDimension(StrEnum):
    COMPLETENESS = "completeness"
    TIMING = "timing"
    ORIGIN_DESTINATION = "origin_destination"
    BUDGET = "budget"
    PREFERENCE = "preference"
    ROUTE = "route"


class Severity(StrEnum):
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"


class EventType(StrEnum):
    MESSAGE = "message"
    THINKING = "thinking"
    PROGRESS = "progress"
    TRAVEL_DATA = "travel_data"
    PLAN_HTML = "plan_html"
    PLAN_UPDATE = "plan_update"
    USER_INTERACTION = "user_interaction"
    SUGGESTIONS = "suggestions"
    AGENT_SWITCH = "agent-switch"
    INTERRUPTED = "interrupted"
    BOOKING_RESULT = "booking_result"
    DONE = "done"


class IntentSource(StrEnum):
    RULE = "RULE"
    VECTOR = "VECTOR"
    LLM = "LLM"
    FALLBACK = "FALLBACK"
