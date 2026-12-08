"""Human handover queue creation and reviewer action handling."""

from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.database.tables import HumanReviewTable, LeadTable
from app.models.schemas import HumanReviewActionRequest, LeadStatus
from app.services.crm_service import log_activity, write_audit_log
from app.workflows.routing import transition_lead_status


def create_human_review(
    db: Session,
    lead: LeadTable,
    reason: str,
    previous_ai_decision: str,
    suggested_next_action: str,
) -> HumanReviewTable:
    """Add lead to human review queue if an open pending review does not already exist."""
    existing = (
        db.query(HumanReviewTable)
        .filter(
            HumanReviewTable.lead_id == lead.lead_id,
            HumanReviewTable.review_status == "PENDING",
        )
        .first()
    )
    if existing:
        existing.reason = reason
        existing.previous_ai_decision = previous_ai_decision
        existing.suggested_next_action = suggested_next_action
        return existing

    review = HumanReviewTable(
        lead_id=lead.lead_id,
        reason=reason,
        previous_ai_decision=previous_ai_decision,
        suggested_next_action=suggested_next_action,
        review_status="PENDING",
    )
    db.add(review)
    db.flush()

    log_activity(
        db,
        lead_id=lead.lead_id,
        activity_type="HUMAN_HANDOVER_CREATED",
        actor="routing_engine",
        description=f"Queued for human review: {reason}",
        metadata={"review_id": review.id},
    )
    write_audit_log(
        db,
        event_type="HUMAN_REVIEW_QUEUED",
        actor="routing_engine",
        summary=f"Lead {lead.lead_id} routed to human review ({reason}).",
        lead_id=lead.lead_id,
        details={"review_id": review.id},
    )
    return review


def list_human_reviews(db: Session, status: str | None = None) -> list[HumanReviewTable]:
    query = db.query(HumanReviewTable)
    if status and status != "ALL":
        query = query.filter(HumanReviewTable.review_status == status)
    return query.order_by(HumanReviewTable.created_at.desc()).all()


def apply_human_review_action(
    db: Session,
    review_id: int,
    req: HumanReviewActionRequest,
) -> HumanReviewTable:
    """Process reviewer decision: accept, reject, override category, assign owner, or close."""
    review = db.query(HumanReviewTable).filter(HumanReviewTable.id == review_id).first()
    if not review:
        raise ValueError(f"Human review item {review_id} not found.")

    lead = db.query(LeadTable).filter(LeadTable.lead_id == review.lead_id).first()
    if not lead:
        raise ValueError(f"Lead {review.lead_id} not found.")

    now = datetime.now(timezone.utc)
    if req.notes:
        existing_notes = f"{review.reviewer_notes}\n" if review.reviewer_notes else ""
        review.reviewer_notes = f"{existing_notes}[{req.reviewer_name}] {req.notes}".strip()

    if req.assigned_owner:
        review.assigned_owner = req.assigned_owner.strip()
        lead.owner = req.assigned_owner.strip()

    if req.action == "ACCEPT":
        review.review_status = "ACCEPTED"
        review.reviewed_at = now
        log_activity(
            db,
            lead_id=lead.lead_id,
            activity_type="REVIEW_ACCEPTED",
            actor=req.reviewer_name,
            description="Human reviewer accepted AI handover assessment.",
        )
    elif req.action == "REJECT":
        review.review_status = "REJECTED"
        review.reviewed_at = now
        log_activity(
            db,
            lead_id=lead.lead_id,
            activity_type="REVIEW_REJECTED",
            actor=req.reviewer_name,
            description=f"Human reviewer rejected AI classification. Notes: {req.notes or 'N/A'}",
        )
    elif req.action == "OVERRIDE":
        if not req.override_category or not req.override_reason:
            raise ValueError("OVERRIDE action requires both override_category and override_reason.")
        old_cat = lead.lead_category
        lead.lead_category = req.override_category.value
        lead.score_reason = f"Human override ({old_cat} -> {req.override_category.value}): {req.override_reason}"
        review.override_category = req.override_category.value
        review.override_reason = req.override_reason
        review.review_status = "OVERRIDDEN"
        review.reviewed_at = now
        log_activity(
            db,
            lead_id=lead.lead_id,
            activity_type="CATEGORY_OVERRIDDEN",
            actor=req.reviewer_name,
            description=f"Overrode category {old_cat} -> {req.override_category.value}: {req.override_reason}",
        )
    elif req.action == "ASSIGN":
        if not req.assigned_owner:
            raise ValueError("ASSIGN action requires assigned_owner.")
        log_activity(
            db,
            lead_id=lead.lead_id,
            activity_type="OWNER_ASSIGNED",
            actor=req.reviewer_name,
            description=f"Assigned lead owner to {req.assigned_owner}.",
        )
    elif req.action == "CLOSE":
        review.review_status = "CLOSED"
        review.reviewed_at = now
        transition_lead_status(
            db,
            lead,
            LeadStatus.CLOSED,
            actor=req.reviewer_name,
            reason=f"Closed after human review. {req.notes or ''}".strip(),
        )

    lead.updated_at = now
    write_audit_log(
        db,
        event_type="HUMAN_REVIEW_ACTION",
        actor=req.reviewer_name,
        summary=f"Review #{review.id} action={req.action} for lead {lead.lead_id}.",
        lead_id=lead.lead_id,
        details={"action": req.action, "override_category": req.override_category.value if req.override_category else None},
    )
    return review
