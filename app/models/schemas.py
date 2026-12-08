"""Structured Pydantic schemas for LeadFlow AI."""

from datetime import datetime
from enum import Enum
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field, field_validator


class LeadSource(str, Enum):
    INSTAGRAM = "instagram"
    WEBSITE = "website"


class LeadCategory(str, Enum):
    HOT = "HOT"
    WARM = "WARM"
    COLD = "COLD"


class LeadStatus(str, Enum):
    NEW = "NEW"
    QUALIFYING = "QUALIFYING"
    SCORED = "SCORED"
    FOLLOW_UP_SENT = "FOLLOW_UP_SENT"
    HANDED_OVER = "HANDED_OVER"
    CLOSED = "CLOSED"
    OPTED_OUT = "OPTED_OUT"


class QualificationStatus(str, Enum):
    PENDING = "PENDING"
    COMPLETED = "COMPLETED"
    NEEDS_CLARIFICATION = "NEEDS_CLARIFICATION"
    FAILED_FALLBACK = "FAILED_FALLBACK"


class InstagramWebhookPayload(BaseModel):
    """Incoming payload from Instagram DM / Lead webhook."""

    instagram_user_id: str = Field(..., min_length=1, description="Channel-specific Instagram user ID")
    username: Optional[str] = Field(default=None, description="Instagram handle or display name")
    message_text: str = Field(..., min_length=1, description="Customer enquiry message")
    message_id: str = Field(..., min_length=1, description="Unique webhook/message ID for idempotency")
    timestamp: Optional[datetime] = Field(default=None)
    email: Optional[str] = Field(default=None, description="Optional contact email if shared")
    phone: Optional[str] = Field(default=None, description="Optional contact phone if shared")
    name: Optional[str] = Field(default=None, description="Optional full name if shared")
    company: Optional[str] = Field(default=None)
    location: Optional[str] = Field(default=None)


class WebsiteWebhookPayload(BaseModel):
    """Incoming payload from Website contact/enquiry form."""

    name: Optional[str] = Field(default=None)
    email: Optional[str] = Field(default=None)
    phone: Optional[str] = Field(default=None)
    company: Optional[str] = Field(default=None)
    location: Optional[str] = Field(default=None)
    enquiry_message: str = Field(..., min_length=1, description="Customer enquiry message")
    submission_id: str = Field(..., min_length=1, description="Unique submission ID for idempotency")
    timestamp: Optional[datetime] = Field(default=None)


class NormalizedLeadInput(BaseModel):
    """Channel-agnostic normalized lead payload."""

    source: LeadSource
    external_id: str
    event_id: str
    name: Optional[str] = None
    username: Optional[str] = None
    email: Optional[str] = None
    phone: Optional[str] = None
    company: Optional[str] = None
    location: Optional[str] = None
    message: str
    timestamp: datetime


class QualificationExtraction(BaseModel):
    """Structured output returned by the AI Qualification Agent."""

    customer_name: Optional[str] = Field(default=None)
    contact_email: Optional[str] = Field(default=None)
    contact_phone: Optional[str] = Field(default=None)
    company_name: Optional[str] = Field(default=None)
    location: Optional[str] = Field(default=None)
    service_required: Optional[str] = Field(default=None)
    service_clarity: Literal["clear", "partial", "none"] = Field(default="none")
    budget: Optional[str] = Field(default=None)
    budget_suitability: Literal["high", "medium", "low", "unknown"] = Field(default="unknown")
    timeline: Optional[str] = Field(default=None)
    timeline_urgency: Literal["immediate", "short_term", "exploratory", "unknown"] = Field(
        default="unknown"
    )
    decision_maker: Optional[bool] = Field(default=None)
    decision_authority_level: Literal["decision_maker", "influencer", "non_decision_maker", "unknown"] = (
        Field(default="unknown")
    )
    buying_intent: Literal["strong", "moderate", "low", "unknown"] = Field(default="unknown")
    important_requirements: list[str] = Field(default_factory=list)
    missing_information: list[str] = Field(default_factory=list)
    clarifying_questions: list[str] = Field(default_factory=list)
    evidence_notes: Optional[str] = Field(default=None)
    prompt_injection_detected: bool = Field(default=False)
    sensitivity_flags: list[str] = Field(default_factory=list)

    @field_validator("clarifying_questions")
    @classmethod
    def cap_clarifying_questions(cls, v: list[str]) -> list[str]:
        cleaned = [q.strip() for q in v if q and q.strip()]
        return cleaned[:2]


class QualificationResult(BaseModel):
    """Wrapper including runtime telemetry for qualification execution."""

    extraction: QualificationExtraction
    mode: Literal["gemini", "deterministic_fallback"]
    prompt_version: str
    model_name: str
    latency_ms: float
    estimated_tokens: int = 0
    estimated_cost_usd: float = 0.0
    repair_attempted: bool = False
    error_message: Optional[str] = None


class ScoringResult(BaseModel):
    """Deterministic Python lead scoring result."""

    score: int = Field(..., ge=0, le=100)
    category: LeadCategory
    reason: str
    confidence: float = Field(..., ge=0.0, le=1.0)
    signals: list[str] = Field(default_factory=list)
    signal_breakdown: dict[str, int] = Field(default_factory=dict)
    requires_human_review: bool = False
    human_review_reasons: list[str] = Field(default_factory=list)


class ActivityRecord(BaseModel):
    id: int
    lead_id: str
    activity_type: str
    actor: str
    description: str
    old_status: Optional[str] = None
    new_status: Optional[str] = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class FollowUpRecord(BaseModel):
    id: int
    lead_id: str
    action_id: str
    channel: str
    followup_type: str
    template_id: str
    message_body: str
    delivery_status: str
    attempt_count: int
    last_error: Optional[str] = None
    created_at: datetime
    sent_at: Optional[datetime] = None


class HumanReviewRecord(BaseModel):
    id: int
    lead_id: str
    reason: str
    previous_ai_decision: str
    suggested_next_action: str
    review_status: str
    reviewer_notes: Optional[str] = None
    assigned_owner: Optional[str] = None
    override_category: Optional[str] = None
    override_reason: Optional[str] = None
    created_at: datetime
    reviewed_at: Optional[datetime] = None


class ErrorQueueRecord(BaseModel):
    id: int
    lead_id: Optional[str] = None
    webhook_event_id: Optional[str] = None
    error_type: str
    error_description: str
    retry_count: int
    max_retries: int
    processing_status: str
    last_attempt: datetime
    created_at: datetime


class LeadSchema(BaseModel):
    """Standardized CRM Lead schema."""

    lead_id: str
    source: str
    external_id: str
    name: Optional[str] = None
    email: Optional[str] = None
    phone: Optional[str] = None
    company: Optional[str] = None
    location: Optional[str] = None
    message: str
    service_required: Optional[str] = None
    budget: Optional[str] = None
    timeline: Optional[str] = None
    decision_maker: Optional[bool] = None
    buying_intent: Optional[str] = None
    important_requirements: list[str] = Field(default_factory=list)
    missing_information: list[str] = Field(default_factory=list)
    clarifying_questions: list[str] = Field(default_factory=list)
    qualification_status: str
    qualification_mode: str = "deterministic_fallback"
    lead_score: Optional[int] = None
    lead_category: Optional[str] = None
    confidence: Optional[float] = None
    score_reason: Optional[str] = None
    score_signals: list[str] = Field(default_factory=list)
    status: str
    owner: Optional[str] = None
    booking_status: str = "NONE"
    proposed_slots: list[str] = Field(default_factory=list)
    confirmed_meeting: Optional[dict[str, Any]] = None
    created_at: datetime
    updated_at: datetime
    activity_history: list[ActivityRecord] = Field(default_factory=list)
    opt_out: bool = False


class WorkflowExecutionResponse(BaseModel):
    """Response returned after processing an incoming webhook or simulated lead."""

    lead: LeadSchema
    duplicate_detected: bool = False
    idempotent_replay: bool = False
    qualification: Optional[QualificationResult] = None
    scoring: Optional[ScoringResult] = None
    routing_action: str
    followup: Optional[FollowUpRecord] = None
    human_review: Optional[HumanReviewRecord] = None
    clarifying_questions: list[str] = Field(default_factory=list)


class HumanReviewActionRequest(BaseModel):
    """Action submitted by a human reviewer on a handover queue item."""

    action: Literal["ACCEPT", "REJECT", "OVERRIDE", "ASSIGN", "CLOSE"]
    override_category: Optional[LeadCategory] = None
    override_reason: Optional[str] = None
    assigned_owner: Optional[str] = None
    notes: Optional[str] = None
    reviewer_name: str = "Human Reviewer"


class BookingConfirmationRequest(BaseModel):
    """Explicit confirmation of a consultation meeting slot for a HOT lead."""

    selected_slot: str = Field(..., min_length=3)
    platform: Literal["Google Meet", "Microsoft Teams"] = "Google Meet"
    confirmed_by: str = "Customer"


class FollowUpRetryRequest(BaseModel):
    """Manual retry request for a failed follow-up delivery."""

    force_success: bool = True
    actor: str = "Operator"
