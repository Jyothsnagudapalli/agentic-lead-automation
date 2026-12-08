"""SQLAlchemy ORM table definitions for LeadFlow AI CRM."""

from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import declarative_base, relationship

Base = declarative_base()


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class LeadTable(Base):
    __tablename__ = "leads"

    lead_id = Column(String(36), primary_key=True, index=True)
    source = Column(String(32), nullable=False, index=True)
    external_id = Column(String(128), nullable=False, index=True)
    channel_ids_json = Column(Text, nullable=False, default="{}")

    name = Column(String(200), nullable=True)
    email = Column(String(255), nullable=True, index=True)
    phone = Column(String(64), nullable=True, index=True)
    company = Column(String(200), nullable=True)
    location = Column(String(200), nullable=True)
    message = Column(Text, nullable=False)

    service_required = Column(String(255), nullable=True)
    budget = Column(String(128), nullable=True)
    timeline = Column(String(128), nullable=True)
    decision_maker = Column(Boolean, nullable=True)
    buying_intent = Column(String(64), nullable=True)

    important_requirements_json = Column(Text, nullable=False, default="[]")
    missing_information_json = Column(Text, nullable=False, default="[]")
    clarifying_questions_json = Column(Text, nullable=False, default="[]")

    qualification_status = Column(String(32), nullable=False, default="PENDING")
    qualification_mode = Column(String(32), nullable=False, default="deterministic_fallback")

    lead_score = Column(Integer, nullable=True)
    lead_category = Column(String(16), nullable=True, index=True)
    confidence = Column(Float, nullable=True)
    score_reason = Column(Text, nullable=True)
    score_signals_json = Column(Text, nullable=False, default="[]")

    status = Column(String(32), nullable=False, default="NEW", index=True)
    owner = Column(String(128), nullable=True)
    opt_out = Column(Boolean, nullable=False, default=False)

    booking_status = Column(String(32), nullable=False, default="NONE")
    proposed_slots_json = Column(Text, nullable=False, default="[]")
    confirmed_meeting_json = Column(Text, nullable=True)

    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)

    activities = relationship(
        "LeadActivityTable",
        back_populates="lead",
        cascade="all, delete-orphan",
        order_by="LeadActivityTable.created_at.asc()",
    )
    followups = relationship(
        "FollowUpTable",
        back_populates="lead",
        cascade="all, delete-orphan",
        order_by="FollowUpTable.created_at.asc()",
    )
    reviews = relationship(
        "HumanReviewTable",
        back_populates="lead",
        cascade="all, delete-orphan",
        order_by="HumanReviewTable.created_at.desc()",
    )

    __table_args__ = (
        Index("ix_leads_source_external", "source", "external_id"),
    )


class LeadActivityTable(Base):
    __tablename__ = "lead_activities"

    id = Column(Integer, primary_key=True, autoincrement=True)
    lead_id = Column(String(36), ForeignKey("leads.lead_id"), nullable=False, index=True)
    activity_type = Column(String(64), nullable=False)
    actor = Column(String(128), nullable=False)
    description = Column(Text, nullable=False)
    old_status = Column(String(32), nullable=True)
    new_status = Column(String(32), nullable=True)
    metadata_json = Column(Text, nullable=False, default="{}")
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)

    lead = relationship("LeadTable", back_populates="activities")


class FollowUpTable(Base):
    __tablename__ = "followups"

    id = Column(Integer, primary_key=True, autoincrement=True)
    lead_id = Column(String(36), ForeignKey("leads.lead_id"), nullable=False, index=True)
    action_id = Column(String(128), nullable=False, unique=True, index=True)
    channel = Column(String(32), nullable=False)
    followup_type = Column(String(64), nullable=False)
    template_id = Column(String(64), nullable=False)
    message_body = Column(Text, nullable=False)
    delivery_status = Column(String(32), nullable=False, default="PROPOSED")
    attempt_count = Column(Integer, nullable=False, default=0)
    last_error = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    sent_at = Column(DateTime(timezone=True), nullable=True)

    lead = relationship("LeadTable", back_populates="followups")


class AuditLogTable(Base):
    __tablename__ = "audit_logs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    lead_id = Column(String(36), nullable=True, index=True)
    event_type = Column(String(64), nullable=False, index=True)
    actor = Column(String(128), nullable=False)
    model_name = Column(String(128), nullable=True)
    prompt_version = Column(String(32), nullable=True)
    qualification_mode = Column(String(32), nullable=True)
    summary = Column(Text, nullable=False)
    details_json = Column(Text, nullable=False, default="{}")
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)


class ErrorQueueTable(Base):
    __tablename__ = "error_queue"

    id = Column(Integer, primary_key=True, autoincrement=True)
    lead_id = Column(String(36), nullable=True, index=True)
    webhook_event_id = Column(String(128), nullable=True, index=True)
    error_type = Column(String(64), nullable=False)
    error_description = Column(Text, nullable=False)
    payload_json = Column(Text, nullable=False, default="{}")
    retry_count = Column(Integer, nullable=False, default=0)
    max_retries = Column(Integer, nullable=False, default=3)
    processing_status = Column(String(32), nullable=False, default="PENDING", index=True)
    last_attempt = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)


class HumanReviewTable(Base):
    __tablename__ = "human_review"

    id = Column(Integer, primary_key=True, autoincrement=True)
    lead_id = Column(String(36), ForeignKey("leads.lead_id"), nullable=False, index=True)
    reason = Column(Text, nullable=False)
    previous_ai_decision = Column(Text, nullable=False)
    suggested_next_action = Column(Text, nullable=False)
    review_status = Column(String(32), nullable=False, default="PENDING", index=True)
    reviewer_notes = Column(Text, nullable=True)
    assigned_owner = Column(String(128), nullable=True)
    override_category = Column(String(16), nullable=True)
    override_reason = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    reviewed_at = Column(DateTime(timezone=True), nullable=True)

    lead = relationship("LeadTable", back_populates="reviews")


class ProcessedWebhookTable(Base):
    __tablename__ = "processed_webhooks"

    event_id = Column(String(160), primary_key=True)
    source = Column(String(32), nullable=False)
    lead_id = Column(String(36), nullable=False, index=True)
    status = Column(String(32), nullable=False, default="PROCESSED")
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
