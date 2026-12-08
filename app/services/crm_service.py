"""CRM persistence, search, filtering, activity logging, and masked audit logging."""

import json
import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.database.tables import (
    AuditLogTable,
    ErrorQueueTable,
    FollowUpTable,
    HumanReviewTable,
    LeadActivityTable,
    LeadTable,
)
from app.models.schemas import (
    ActivityRecord,
    FollowUpRecord,
    HumanReviewRecord,
    LeadSchema,
    LeadStatus,
    NormalizedLeadInput,
)
from app.security.guardrails import mask_email, mask_phone, mask_text_pii
from app.services.deduplication import record_channel_id


def _safe_json_loads(raw: str | None, default: Any) -> Any:
    if not raw:
        return default
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return default


def generate_lead_id() -> str:
    return f"LD-{uuid.uuid4().hex[:10].upper()}"


def log_activity(
    db: Session,
    lead_id: str,
    activity_type: str,
    actor: str,
    description: str,
    old_status: str | None = None,
    new_status: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> LeadActivityTable:
    activity = LeadActivityTable(
        lead_id=lead_id,
        activity_type=activity_type,
        actor=actor,
        description=description,
        old_status=old_status,
        new_status=new_status,
        metadata_json=json.dumps(metadata or {}),
    )
    db.add(activity)
    return activity


def _mask_audit_value(key: str, val: Any) -> Any:
    """Recursively mask PII and strip secret keys inside audit log payloads."""
    lowered_key = key.lower()
    if any(secret_kw in lowered_key for secret_kw in ("api_key", "secret", "token", "password")):
        return "[REDACTED]"
    if lowered_key in {"email", "contact_email"} and isinstance(val, str):
        return mask_email(val)
    if lowered_key in {"phone", "contact_phone"} and isinstance(val, str):
        return mask_phone(val)
    if isinstance(val, str):
        return mask_text_pii(val)
    if isinstance(val, dict):
        return {k: _mask_audit_value(str(k), v) for k, v in val.items()}
    if isinstance(val, list):
        return [_mask_audit_value(key, item) for item in val]
    return val


def write_audit_log(
    db: Session,
    event_type: str,
    actor: str,
    summary: str,
    lead_id: str | None = None,
    details: dict[str, Any] | None = None,
    model_name: str | None = None,
    prompt_version: str | None = None,
    qualification_mode: str | None = None,
) -> AuditLogTable:
    """Persist structured audit log with PII fields masked and model/prompt metadata."""
    masked_details: dict[str, Any] = {
        str(k): _mask_audit_value(str(k), v) for k, v in (details or {}).items()
    }

    entry = AuditLogTable(
        lead_id=lead_id,
        event_type=event_type,
        actor=actor,
        model_name=model_name,
        prompt_version=prompt_version,
        qualification_mode=qualification_mode,
        summary=mask_text_pii(summary),
        details_json=json.dumps(masked_details),
    )
    db.add(entry)
    return entry


def create_lead(db: Session, normalized: NormalizedLeadInput) -> LeadTable:
    """Create a new lead record in the CRM database."""
    lead_id = generate_lead_id()
    now = datetime.now(timezone.utc)
    lead = LeadTable(
        lead_id=lead_id,
        source=normalized.source.value,
        external_id=normalized.external_id,
        channel_ids_json=json.dumps({normalized.source.value: [normalized.external_id]}),
        name=normalized.name,
        email=normalized.email,
        phone=normalized.phone,
        company=normalized.company,
        location=normalized.location,
        message=normalized.message,
        qualification_status="PENDING",
        status=LeadStatus.NEW.value,
        created_at=now,
        updated_at=now,
    )
    db.add(lead)
    db.flush()

    log_activity(
        db,
        lead_id=lead_id,
        activity_type="LEAD_CAPTURED",
        actor="webhook_ingest",
        description=f"Captured new lead from {normalized.source.value} ({normalized.event_id}).",
        new_status=LeadStatus.NEW.value,
        metadata={"source": normalized.source.value, "event_id": normalized.event_id},
    )
    write_audit_log(
        db,
        event_type="LEAD_CREATED",
        actor="system",
        summary=f"Created lead {lead_id} from {normalized.source.value}.",
        lead_id=lead_id,
        details={
            "source": normalized.source.value,
            "email": normalized.email,
            "phone": normalized.phone,
        },
    )
    return lead


def merge_duplicate_lead(
    db: Session,
    existing: LeadTable,
    normalized: NormalizedLeadInput,
    match_reason: str,
) -> LeadTable:
    """Enrich an existing lead with newly arrived channel/contact info without duplicating."""
    existing.name = existing.name or normalized.name
    existing.email = existing.email or normalized.email
    existing.phone = existing.phone or normalized.phone
    existing.company = existing.company or normalized.company
    existing.location = existing.location or normalized.location
    if normalized.message and normalized.message not in existing.message:
        existing.message = f"{existing.message}\n\n[Follow-up enquiry via {normalized.source.value}]: {normalized.message}"
    record_channel_id(existing, normalized.source.value, normalized.external_id)
    existing.updated_at = datetime.now(timezone.utc)

    log_activity(
        db,
        lead_id=existing.lead_id,
        activity_type="DUPLICATE_MERGED",
        actor="deduplication_service",
        description=f"Merged incoming {normalized.source.value} enquiry into existing lead ({match_reason}).",
        metadata={"source": normalized.source.value, "match_reason": match_reason, "event_id": normalized.event_id},
    )
    write_audit_log(
        db,
        event_type="DUPLICATE_MERGED",
        actor="deduplication_service",
        summary=f"Merged {normalized.source.value} event into {existing.lead_id} ({match_reason}).",
        lead_id=existing.lead_id,
        details={"match_reason": match_reason, "email": normalized.email, "phone": normalized.phone},
    )
    return existing


def to_lead_schema(lead: LeadTable, include_activities: bool = True) -> LeadSchema:
    activities: list[ActivityRecord] = []
    if include_activities:
        activities = [
            ActivityRecord(
                id=a.id,
                lead_id=a.lead_id,
                activity_type=a.activity_type,
                actor=a.actor,
                description=a.description,
                old_status=a.old_status,
                new_status=a.new_status,
                metadata=_safe_json_loads(a.metadata_json, {}),
                created_at=a.created_at,
            )
            for a in (lead.activities or [])
        ]

    return LeadSchema(
        lead_id=lead.lead_id,
        source=lead.source,
        external_id=lead.external_id,
        name=lead.name,
        email=lead.email,
        phone=lead.phone,
        company=lead.company,
        location=lead.location,
        message=lead.message,
        service_required=lead.service_required,
        budget=lead.budget,
        timeline=lead.timeline,
        decision_maker=lead.decision_maker,
        buying_intent=lead.buying_intent,
        important_requirements=_safe_json_loads(lead.important_requirements_json, []),
        missing_information=_safe_json_loads(lead.missing_information_json, []),
        clarifying_questions=_safe_json_loads(lead.clarifying_questions_json, []),
        qualification_status=lead.qualification_status,
        qualification_mode=lead.qualification_mode,
        lead_score=lead.lead_score,
        lead_category=lead.lead_category,
        confidence=lead.confidence,
        score_reason=lead.score_reason,
        score_signals=_safe_json_loads(lead.score_signals_json, []),
        status=lead.status,
        owner=lead.owner,
        booking_status=lead.booking_status,
        proposed_slots=_safe_json_loads(lead.proposed_slots_json, []),
        confirmed_meeting=_safe_json_loads(lead.confirmed_meeting_json, None),
        created_at=lead.created_at,
        updated_at=lead.updated_at,
        activity_history=activities,
        opt_out=lead.opt_out,
    )


def to_followup_record(f: FollowUpTable) -> FollowUpRecord:
    return FollowUpRecord(
        id=f.id,
        lead_id=f.lead_id,
        action_id=f.action_id,
        channel=f.channel,
        followup_type=f.followup_type,
        template_id=f.template_id,
        message_body=f.message_body,
        delivery_status=f.delivery_status,
        attempt_count=f.attempt_count,
        last_error=f.last_error,
        created_at=f.created_at,
        sent_at=f.sent_at,
    )


def to_human_review_record(r: HumanReviewTable) -> HumanReviewRecord:
    return HumanReviewRecord(
        id=r.id,
        lead_id=r.lead_id,
        reason=r.reason,
        previous_ai_decision=r.previous_ai_decision,
        suggested_next_action=r.suggested_next_action,
        review_status=r.review_status,
        reviewer_notes=r.reviewer_notes,
        assigned_owner=r.assigned_owner,
        override_category=r.override_category,
        override_reason=r.override_reason,
        created_at=r.created_at,
        reviewed_at=r.reviewed_at,
    )


def list_leads(
    db: Session,
    search: str | None = None,
    category: str | None = None,
    status: str | None = None,
    source: str | None = None,
    limit: int = 200,
) -> list[LeadSchema]:
    query = db.query(LeadTable)
    if category and category != "ALL":
        query = query.filter(LeadTable.lead_category == category)
    if status and status != "ALL":
        query = query.filter(LeadTable.status == status)
    if source and source != "ALL":
        query = query.filter(LeadTable.source == source)
    if search and search.strip():
        term = f"%{search.strip()}%"
        query = query.filter(
            or_(
                LeadTable.name.ilike(term),
                LeadTable.email.ilike(term),
                LeadTable.company.ilike(term),
                LeadTable.service_required.ilike(term),
                LeadTable.message.ilike(term),
                LeadTable.lead_id.ilike(term),
            )
        )
    rows = query.order_by(LeadTable.created_at.desc()).limit(limit).all()
    return [to_lead_schema(row, include_activities=False) for row in rows]


def get_lead_detail(db: Session, lead_id: str) -> dict[str, Any] | None:
    lead = db.query(LeadTable).filter(LeadTable.lead_id == lead_id).first()
    if not lead:
        return None
    return {
        "lead": to_lead_schema(lead, include_activities=True).model_dump(mode="json"),
        "followups": [to_followup_record(f).model_dump(mode="json") for f in (lead.followups or [])],
        "human_reviews": [to_human_review_record(r).model_dump(mode="json") for r in (lead.reviews or [])],
    }


def get_overview_metrics(db: Session) -> dict[str, Any]:
    leads = db.query(LeadTable).all()
    total = len(leads)
    hot = sum(1 for l in leads if l.lead_category == "HOT")
    warm = sum(1 for l in leads if l.lead_category == "WARM")
    cold = sum(1 for l in leads if l.lead_category == "COLD")
    pending_reviews = (
        db.query(HumanReviewTable)
        .filter(HumanReviewTable.review_status == "PENDING")
        .count()
    )
    followups_sent = (
        db.query(FollowUpTable)
        .filter(FollowUpTable.delivery_status == "SENT")
        .count()
    )
    open_errors = (
        db.query(ErrorQueueTable)
        .filter(ErrorQueueTable.processing_status.in_(["PENDING", "RETRYING"]))
        .count()
    )

    by_source: dict[str, int] = {}
    by_status: dict[str, int] = {}
    by_mode: dict[str, int] = {}
    lead_names: dict[str, str] = {}
    for l in leads:
        by_source[l.source] = by_source.get(l.source, 0) + 1
        by_status[l.status] = by_status.get(l.status, 0) + 1
        by_mode[l.qualification_mode] = by_mode.get(l.qualification_mode, 0) + 1
        lead_names[l.lead_id] = l.name or l.external_id

    recent_activities = (
        db.query(LeadActivityTable)
        .order_by(LeadActivityTable.created_at.desc(), LeadActivityTable.id.desc())
        .limit(25)
        .all()
    )

    return {
        "total_leads": total,
        "hot_leads": hot,
        "warm_leads": warm,
        "cold_leads": cold,
        "pending_human_reviews": pending_reviews,
        "followups_sent": followups_sent,
        "open_errors": open_errors,
        "category_distribution": {"HOT": hot, "WARM": warm, "COLD": cold},
        "source_distribution": by_source,
        "status_distribution": by_status,
        "mode_distribution": by_mode,
        "recent_activity": [
            {
                "id": a.id,
                "lead_id": a.lead_id,
                "lead_name": lead_names.get(a.lead_id, a.lead_id),
                "activity_type": a.activity_type,
                "actor": a.actor,
                "description": mask_text_pii(a.description),
                "old_status": a.old_status,
                "new_status": a.new_status,
                "created_at": a.created_at.isoformat() if a.created_at else None,
            }
            for a in recent_activities
        ],
    }
