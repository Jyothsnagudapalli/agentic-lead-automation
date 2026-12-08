"""Template-constrained automated follow-up and consultation booking service."""

import json
import random
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.config import get_settings
from app.database.tables import FollowUpTable, LeadTable
from app.models.schemas import BookingConfirmationRequest, LeadStatus
from app.security.guardrails import validate_outgoing_message
from app.services.crm_service import log_activity, write_audit_log
from app.services.error_service import record_error, sleep_backoff
from app.workflows.routing import transition_lead_status


def generate_proposed_slots() -> list[str]:
    """Return concrete future proposed slots without claiming any slot is already booked."""
    now = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    slot1 = (now + timedelta(days=1, hours=5)).strftime("%a %d %b, %H:%M UTC")
    slot2 = (now + timedelta(days=2, hours=9)).strftime("%a %d %b, %H:%M UTC")
    return [slot1, slot2]


def build_followup_message(
    lead: LeadTable,
    followup_type: str,
    clarifying_questions: list[str],
    proposed_slots: list[str] | None = None,
) -> tuple[str, str]:
    """Build an approved-template message without fabricated prices, discounts, or guarantees."""
    greeting_name = lead.name or "there"
    service_phrase = lead.service_required or "your technology project"

    if followup_type == "HOT_BOOKING":
        slots = proposed_slots or generate_proposed_slots()
        slot_lines = "\n".join(f"- Option {idx + 1}: {s}" for idx, s in enumerate(slots))
        body = (
            f"Hi {greeting_name}, thank you for reaching out regarding {service_phrase}. "
            f"We would be glad to schedule an introductory consultation via Google Meet or Microsoft Teams.\n\n"
            f"Please let us know if either of these proposed times works for you (no slot is reserved until you confirm):\n"
            f"{slot_lines}\n\n"
            f"If you prefer another time or channel, please reply with your availability. "
            f"Reply STOP anytime to opt out."
        )
        return "TPL_HOT_BOOKING_V1", body

    if followup_type == "WARM_CLARIFICATION":
        questions = clarifying_questions[:2] or [
            "Could you share your target timeline for starting the project?",
            "Do you have an approximate budget range in mind so we can recommend the right approach?",
        ]
        q_lines = "\n".join(f"{idx + 1}. {q}" for idx, q in enumerate(questions))
        body = (
            f"Hi {greeting_name}, thanks for contacting us about {service_phrase}. "
            f"To connect you with the right specialist, could you clarify a couple of quick details?\n\n"
            f"{q_lines}\n\n"
            f"Once we have these details, we can propose relevant next steps. Reply STOP anytime to opt out."
        )
        return "TPL_WARM_CLARIFY_V1", body

    # COLD_NURTURE
    body = (
        f"Hi {greeting_name}, thank you for getting in touch with us. "
        f"We have noted your enquiry regarding {service_phrase}. Whenever you are ready to explore next steps "
        f"or share specific requirements, feel free to reply here. Reply STOP anytime to opt out."
    )
    return "TPL_COLD_NURTURE_V1", body


def send_automated_followup(
    db: Session,
    lead: LeadTable,
    action_id: str,
    followup_type: str,
    clarifying_questions: list[str],
    simulate_failure: bool = False,
) -> FollowUpTable | None:
    """
    Create and simulate delivery of an automated follow-up while enforcing:
    - Opt-out block
    - Max 2 automated follow-ups per lead
    - Idempotency via action_id
    - No-fabrication message guardrails
    - Error queue logging on delivery failure
    """
    settings = get_settings()

    if lead.opt_out or lead.status == LeadStatus.OPTED_OUT.value:
        log_activity(
            db,
            lead_id=lead.lead_id,
            activity_type="FOLLOWUP_BLOCKED_OPT_OUT",
            actor="followup_service",
            description="Blocked automated follow-up because lead opted out.",
        )
        return None

    existing = db.query(FollowUpTable).filter(FollowUpTable.action_id == action_id).first()
    if existing:
        return existing

    sent_or_proposed_count = (
        db.query(FollowUpTable)
        .filter(
            FollowUpTable.lead_id == lead.lead_id,
            FollowUpTable.delivery_status.in_(["SENT", "PROPOSED"]),
        )
        .count()
    )
    if sent_or_proposed_count >= settings.max_automated_followups:
        log_activity(
            db,
            lead_id=lead.lead_id,
            activity_type="FOLLOWUP_CAP_REACHED",
            actor="followup_service",
            description=f"Skipped follow-up; limit of {settings.max_automated_followups} automated follow-ups reached.",
        )
        return None

    proposed_slots: list[str] = []
    if followup_type == "HOT_BOOKING":
        proposed_slots = generate_proposed_slots()
        lead.booking_status = "PROPOSED"
        lead.proposed_slots_json = json.dumps(proposed_slots)

    template_id, body = build_followup_message(
        lead=lead,
        followup_type=followup_type,
        clarifying_questions=clarifying_questions,
        proposed_slots=proposed_slots,
    )

    is_valid, violations = validate_outgoing_message(
        body, booking_confirmed=(lead.booking_status == "CONFIRMED")
    )
    if not is_valid:
        record_error(
            db,
            error_type="OUTGOING_GUARDRAIL_BLOCKED",
            error_description=f"Blocked follow-up due to guardrail violations: {violations}",
            lead_id=lead.lead_id,
            payload={"action_id": action_id, "violations": violations},
        )
        return None

    followup = FollowUpTable(
        lead_id=lead.lead_id,
        action_id=action_id,
        channel=lead.source,
        followup_type=followup_type,
        template_id=template_id,
        message_body=body,
        delivery_status="PROPOSED",
        attempt_count=0,
    )
    db.add(followup)
    db.flush()

    _attempt_delivery(db, lead, followup, simulate_failure=simulate_failure)
    return followup


def _attempt_delivery(
    db: Session,
    lead: LeadTable,
    followup: FollowUpTable,
    simulate_failure: bool = False,
) -> bool:
    settings = get_settings()
    should_fail = simulate_failure or (
        settings.delivery_simulation_failure_rate > 0
        and random.random() < settings.delivery_simulation_failure_rate
    )

    followup.attempt_count += 1
    if should_fail:
        followup.delivery_status = "FAILED"
        followup.last_error = f"Simulated {lead.source} channel transport timeout."
        record_error(
            db,
            error_type="FOLLOWUP_DELIVERY_FAILED",
            error_description=followup.last_error,
            lead_id=lead.lead_id,
            payload={"followup_id": followup.id, "action_id": followup.action_id},
        )
        log_activity(
            db,
            lead_id=lead.lead_id,
            activity_type="FOLLOWUP_FAILED",
            actor="followup_service",
            description=f"Follow-up #{followup.id} ({followup.followup_type}) delivery failed: {followup.last_error}",
        )
        return False

    followup.delivery_status = "SENT"
    followup.last_error = None
    followup.sent_at = datetime.now(timezone.utc)

    if LeadStatus(lead.status) in {LeadStatus.SCORED, LeadStatus.QUALIFYING, LeadStatus.HANDED_OVER}:
        transition_lead_status(
            db,
            lead,
            LeadStatus.FOLLOW_UP_SENT,
            actor="followup_service",
            reason=f"Delivered {followup.followup_type} message via {lead.source}.",
        )
    else:
        log_activity(
            db,
            lead_id=lead.lead_id,
            activity_type="FOLLOWUP_SENT",
            actor="followup_service",
            description=f"Delivered {followup.followup_type} message via {lead.source}.",
        )

    write_audit_log(
        db,
        event_type="FOLLOWUP_DELIVERED",
        actor="followup_service",
        summary=f"Delivered {followup.followup_type} follow-up #{followup.id} to lead {lead.lead_id}.",
        lead_id=lead.lead_id,
        details={"followup_id": followup.id, "template_id": followup.template_id},
    )
    return True


def retry_followup_delivery(
    db: Session,
    followup_id: int,
    force_success: bool = True,
    actor: str = "Operator",
) -> FollowUpTable:
    """Safely retry a failed follow-up delivery within retry bounds."""
    settings = get_settings()
    followup = db.query(FollowUpTable).filter(FollowUpTable.id == followup_id).first()
    if not followup:
        raise ValueError(f"Follow-up {followup_id} not found.")

    lead = db.query(LeadTable).filter(LeadTable.lead_id == followup.lead_id).first()
    if not lead:
        raise ValueError(f"Lead {followup.lead_id} not found.")

    if lead.opt_out:
        raise ValueError("Cannot retry follow-up for an opted-out lead.")
    if followup.delivery_status == "SENT":
        return followup
    if followup.attempt_count >= settings.delivery_max_retries:
        raise ValueError(f"Max delivery retries ({settings.delivery_max_retries}) reached.")

    sleep_backoff(followup.attempt_count)
    _attempt_delivery(db, lead, followup, simulate_failure=not force_success)
    log_activity(
        db,
        lead_id=lead.lead_id,
        activity_type="FOLLOWUP_MANUAL_RETRY",
        actor=actor,
        description=f"Retried follow-up #{followup.id}; status={followup.delivery_status}.",
    )
    return followup


def confirm_consultation_booking(
    db: Session,
    lead_id: str,
    req: BookingConfirmationRequest,
) -> LeadTable:
    """Confirm a consultation booking only upon explicit confirmation action."""
    lead = db.query(LeadTable).filter(LeadTable.lead_id == lead_id).first()
    if not lead:
        raise ValueError(f"Lead {lead_id} not found.")
    if lead.opt_out:
        raise ValueError("Cannot book a meeting for an opted-out lead.")

    meeting_slug = lead.lead_id.lower().replace("-", "")
    meeting_link = (
        f"https://meet.google.com/sim-{meeting_slug[:4]}-{meeting_slug[4:8]}"
        if req.platform == "Google Meet"
        else f"https://teams.microsoft.com/l/meetup-join/sim-{meeting_slug}"
    )
    meeting_info = {
        "platform": req.platform,
        "slot": req.selected_slot,
        "meeting_link": meeting_link,
        "confirmed_by": req.confirmed_by,
        "confirmed_at": datetime.now(timezone.utc).isoformat(),
        "simulated": True,
    }
    lead.booking_status = "CONFIRMED"
    lead.confirmed_meeting_json = json.dumps(meeting_info)
    lead.updated_at = datetime.now(timezone.utc)

    log_activity(
        db,
        lead_id=lead.lead_id,
        activity_type="CONSULTATION_BOOKED",
        actor=req.confirmed_by,
        description=f"Confirmed {req.platform} consultation for {req.selected_slot}.",
        metadata=meeting_info,
    )
    write_audit_log(
        db,
        event_type="CONSULTATION_BOOKED",
        actor=req.confirmed_by,
        summary=f"Confirmed {req.platform} booking for lead {lead.lead_id}.",
        lead_id=lead.lead_id,
        details={"platform": req.platform, "slot": req.selected_slot},
    )
    return lead
