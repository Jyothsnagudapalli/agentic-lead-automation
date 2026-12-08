"""Deterministic status transitions and automated lead routing rules."""

from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.database.tables import LeadTable
from app.models.schemas import LeadCategory, LeadStatus, ScoringResult
from app.services.crm_service import log_activity, write_audit_log

VALID_TRANSITIONS: dict[LeadStatus, set[LeadStatus]] = {
    LeadStatus.NEW: {
        LeadStatus.QUALIFYING,
        LeadStatus.HANDED_OVER,
        LeadStatus.OPTED_OUT,
    },
    LeadStatus.QUALIFYING: {
        LeadStatus.SCORED,
        LeadStatus.HANDED_OVER,
        LeadStatus.OPTED_OUT,
        LeadStatus.CLOSED,
    },
    LeadStatus.SCORED: {
        LeadStatus.FOLLOW_UP_SENT,
        LeadStatus.HANDED_OVER,
        LeadStatus.CLOSED,
        LeadStatus.OPTED_OUT,
    },
    LeadStatus.FOLLOW_UP_SENT: {
        LeadStatus.QUALIFYING,
        LeadStatus.SCORED,
        LeadStatus.FOLLOW_UP_SENT,
        LeadStatus.HANDED_OVER,
        LeadStatus.CLOSED,
        LeadStatus.OPTED_OUT,
    },
    LeadStatus.HANDED_OVER: {
        LeadStatus.SCORED,
        LeadStatus.FOLLOW_UP_SENT,
        LeadStatus.CLOSED,
        LeadStatus.OPTED_OUT,
    },
    LeadStatus.CLOSED: {
        LeadStatus.QUALIFYING,
        LeadStatus.OPTED_OUT,
    },
    LeadStatus.OPTED_OUT: set(),
}


class InvalidStatusTransitionError(ValueError):
    """Raised when code attempts an invalid CRM lead status transition."""


def transition_lead_status(
    db: Session,
    lead: LeadTable,
    target_status: LeadStatus,
    actor: str,
    reason: str,
) -> None:
    """Central status transition validator; LLM cannot call or override this."""
    current = LeadStatus(lead.status)
    if current == target_status:
        return

    allowed = VALID_TRANSITIONS.get(current, set())
    if target_status not in allowed:
        raise InvalidStatusTransitionError(
            f"Transition from {current.value} to {target_status.value} is not permitted."
        )

    old_status = current.value
    lead.status = target_status.value
    log_activity(
        db,
        lead_id=lead.lead_id,
        activity_type="STATUS_CHANGED",
        actor=actor,
        description=reason,
        old_status=old_status,
        new_status=target_status.value,
    )
    write_audit_log(
        db,
        event_type="STATUS_TRANSITION",
        actor=actor,
        summary=f"Lead {lead.lead_id}: {old_status} -> {target_status.value} ({reason})",
        lead_id=lead.lead_id,
        details={"old_status": old_status, "new_status": target_status.value},
    )


@dataclass
class RoutingDecision:
    """Deterministic routing output derived from score, confidence, and safety overrides."""

    route: str  # HOT_BOOKING | WARM_NURTURE | COLD_PARK | HUMAN_HANDOVER | OPT_OUT
    target_status: LeadStatus
    followup_type: str | None
    handover_reason: str | None
    suggested_next_action: str


def determine_routing(scoring: ScoringResult, opt_out: bool = False) -> RoutingDecision:
    """Select routing action deterministically from scoring result and opt-out state."""
    if opt_out:
        return RoutingDecision(
            route="OPT_OUT",
            target_status=LeadStatus.OPTED_OUT,
            followup_type=None,
            handover_reason=None,
            suggested_next_action="Do not contact. Respect customer opt-out preference.",
        )

    if scoring.requires_human_review:
        reasons = ", ".join(scoring.human_review_reasons) or "Low confidence or sensitive signal"
        return RoutingDecision(
            route="HUMAN_HANDOVER",
            target_status=LeadStatus.HANDED_OVER,
            followup_type=None,
            handover_reason=reasons,
            suggested_next_action="Review enquiry details, verify intent/sensitivity, and respond manually.",
        )

    if scoring.category == LeadCategory.HOT:
        return RoutingDecision(
            route="HOT_BOOKING",
            target_status=LeadStatus.FOLLOW_UP_SENT,
            followup_type="HOT_BOOKING",
            handover_reason=None,
            suggested_next_action="Offer proposed Google Meet / Teams slots and await explicit confirmation.",
        )

    if scoring.category == LeadCategory.WARM:
        return RoutingDecision(
            route="WARM_NURTURE",
            target_status=LeadStatus.FOLLOW_UP_SENT,
            followup_type="WARM_CLARIFICATION",
            handover_reason=None,
            suggested_next_action="Send approved template requesting missing budget, scope, or timeline.",
        )

    return RoutingDecision(
        route="COLD_PARK",
        target_status=LeadStatus.FOLLOW_UP_SENT,
        followup_type="COLD_NURTURE",
        handover_reason=None,
        suggested_next_action="Send single low-touch acknowledgement and park in nurture.",
    )
