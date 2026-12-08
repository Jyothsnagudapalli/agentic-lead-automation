"""End-to-end deterministic workflow orchestrator for LeadFlow AI."""

import json
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.agents.qualification_agent import qualify_lead
from app.agents.scoring_engine import score_lead
from app.database.tables import FollowUpTable, HumanReviewTable, LeadTable
from app.models.schemas import (
    LeadStatus,
    NormalizedLeadInput,
    QualificationStatus,
    WorkflowExecutionResponse,
)
from app.security.guardrails import inspect_customer_message
from app.services.crm_service import (
    create_lead,
    log_activity,
    merge_duplicate_lead,
    to_followup_record,
    to_human_review_record,
    to_lead_schema,
    write_audit_log,
)
from app.services.deduplication import (
    find_duplicate_lead,
    is_webhook_processed,
    mark_webhook_processed,
)
from app.services.error_service import record_error
from app.services.followup_service import send_automated_followup
from app.services.handover_service import create_human_review
from app.workflows.routing import determine_routing, transition_lead_status


def process_normalized_lead(
    db: Session,
    normalized: NormalizedLeadInput,
    prompt_version: str | None = None,
    simulate_delivery_failure: bool = False,
    force_fallback: bool = False,
) -> WorkflowExecutionResponse:
    """
    Execute the full lead automation pipeline with transactional integrity and idempotency.
    The LLM never executes database writes, sends messages, or changes status directly.
    """
    # 1. Webhook idempotency check
    existing_webhook = is_webhook_processed(db, normalized.event_id)
    if existing_webhook:
        existing_lead = (
            db.query(LeadTable)
            .filter(LeadTable.lead_id == existing_webhook.lead_id)
            .first()
        )
        if existing_lead:
            log_activity(
                db,
                lead_id=existing_lead.lead_id,
                activity_type="IDEMPOTENT_REPLAY_IGNORED",
                actor="workflow_orchestrator",
                description=f"Ignored repeated webhook event {normalized.event_id}.",
            )
            db.commit()
            db.refresh(existing_lead)
            return WorkflowExecutionResponse(
                lead=to_lead_schema(existing_lead),
                duplicate_detected=True,
                idempotent_replay=True,
                routing_action="IDEMPOTENT_REPLAY_SKIPPED",
                clarifying_questions=json.loads(existing_lead.clarifying_questions_json or "[]"),
            )

    try:
        guardrails = inspect_customer_message(normalized.message)

        # 2. Deduplicate across email, phone, and channel external IDs
        duplicate_lead, match_reason = find_duplicate_lead(db, normalized)
        duplicate_detected = duplicate_lead is not None

        if duplicate_lead:
            lead = merge_duplicate_lead(db, duplicate_lead, normalized, match_reason or "matched")
        else:
            lead = create_lead(db, normalized)

        # 3. Handle opt-out immediately
        if guardrails.opt_out_detected or lead.opt_out:
            lead.opt_out = True
            if LeadStatus(lead.status) != LeadStatus.OPTED_OUT:
                transition_lead_status(
                    db,
                    lead,
                    LeadStatus.OPTED_OUT,
                    actor="guardrails",
                    reason="Customer requested opt-out / unsubscribe.",
                )
            # Suppress any pending/failed follow-ups already queued for this lead
            pending_followups = (
                db.query(FollowUpTable)
                .filter(
                    FollowUpTable.lead_id == lead.lead_id,
                    FollowUpTable.delivery_status.in_(["PROPOSED", "FAILED"]),
                )
                .all()
            )
            for fu in pending_followups:
                fu.delivery_status = "CANCELLED"
                fu.last_error = "Suppressed due to lead opt-out."

            lead.updated_at = datetime.now(timezone.utc)
            mark_webhook_processed(db, normalized.event_id, normalized.source.value, lead.lead_id)
            write_audit_log(
                db,
                event_type="WORKFLOW_COMPLETED",
                actor="guardrails",
                summary=f"Opt-out enforced for {lead.lead_id}; all automated follow-ups suppressed.",
                lead_id=lead.lead_id,
                model_name="guardrails",
                prompt_version="n/a",
                qualification_mode="opt_out_short_circuit",
                details={
                    "model_name": "guardrails",
                    "prompt_version": "n/a",
                    "qualification_mode": "opt_out_short_circuit",
                    "input_reference": {
                        "event_id": normalized.event_id,
                        "source": normalized.source.value,
                        "external_id": normalized.external_id,
                        "masked_message": normalized.message,
                    },
                    "masked_model_output": {"opt_out_detected": True},
                    "scoring_decision": {"opt_out": True},
                    "routing_decision": "OPT_OUT",
                    "action_taken": "opt_out_suppressed",
                    "timestamp": lead.updated_at.isoformat(),
                },
            )
            db.commit()
            db.refresh(lead)
            return WorkflowExecutionResponse(
                lead=to_lead_schema(lead),
                duplicate_detected=duplicate_detected,
                idempotent_replay=False,
                routing_action="OPT_OUT",
                clarifying_questions=[],
            )

        # 4. Transition to QUALIFYING if permitted
        if LeadStatus(lead.status) in {LeadStatus.NEW, LeadStatus.FOLLOW_UP_SENT, LeadStatus.CLOSED}:
            transition_lead_status(
                db,
                lead,
                LeadStatus.QUALIFYING,
                actor="workflow_orchestrator",
                reason="Starting AI lead qualification.",
            )

        # 5. AI Qualification Agent (returns structured Pydantic output; never writes DB)
        qual_result = qualify_lead(
            lead=normalized,
            prompt_version=prompt_version,
            force_fallback=force_fallback,
        )
        ext = qual_result.extraction

        if qual_result.error_message:
            record_error(
                db,
                error_type="LLM_QUALIFICATION_FALLBACK",
                error_description=f"Gemini API error; used safe fallback: {qual_result.error_message}",
                lead_id=lead.lead_id,
                webhook_event_id=normalized.event_id,
                payload={"prompt_version": qual_result.prompt_version},
            )

        # Persist validated qualification attributes
        lead.name = lead.name or ext.customer_name
        lead.email = lead.email or ext.contact_email
        lead.phone = lead.phone or ext.contact_phone
        lead.company = lead.company or ext.company_name
        lead.location = lead.location or ext.location
        lead.service_required = ext.service_required or lead.service_required
        lead.budget = ext.budget or lead.budget
        lead.timeline = ext.timeline or lead.timeline
        if ext.decision_maker is not None:
            lead.decision_maker = ext.decision_maker
        lead.buying_intent = ext.buying_intent
        lead.important_requirements_json = json.dumps(ext.important_requirements)
        lead.missing_information_json = json.dumps(ext.missing_information)
        lead.clarifying_questions_json = json.dumps(ext.clarifying_questions)
        lead.qualification_mode = qual_result.mode

        if qual_result.error_message:
            lead.qualification_status = QualificationStatus.FAILED_FALLBACK.value
        elif ext.clarifying_questions:
            lead.qualification_status = QualificationStatus.NEEDS_CLARIFICATION.value
        else:
            lead.qualification_status = QualificationStatus.COMPLETED.value

        log_activity(
            db,
            lead_id=lead.lead_id,
            activity_type="LEAD_QUALIFIED",
            actor=f"qualification_agent:{qual_result.mode}",
            description=(
                f"Extracted service={ext.service_required or 'N/A'}, budget={ext.budget or 'N/A'}, "
                f"timeline={ext.timeline or 'N/A'} (prompt {qual_result.prompt_version})."
            ),
            metadata={
                "mode": qual_result.mode,
                "prompt_version": qual_result.prompt_version,
                "latency_ms": qual_result.latency_ms,
                "clarifying_questions": ext.clarifying_questions,
            },
        )

        # 6. Deterministic Scoring Engine
        scoring = score_lead(
            extraction=ext,
            raw_message=normalized.message,
            guardrails=guardrails,
            qualification_mode=qual_result.mode,
        )
        lead.lead_score = scoring.score
        lead.lead_category = scoring.category.value
        lead.confidence = scoring.confidence
        lead.score_reason = scoring.reason
        lead.score_signals_json = json.dumps(scoring.signals)

        if LeadStatus(lead.status) in {LeadStatus.QUALIFYING, LeadStatus.HANDED_OVER, LeadStatus.FOLLOW_UP_SENT}:
            transition_lead_status(
                db,
                lead,
                LeadStatus.SCORED,
                actor="scoring_engine",
                reason=f"Scored {scoring.score}/100 ({scoring.category.value}, confidence={scoring.confidence:.2f}).",
            )

        # 7. Deterministic Routing
        routing = determine_routing(scoring=scoring, opt_out=lead.opt_out)
        followup_row: FollowUpTable | None = None
        review_row: HumanReviewTable | None = None

        if routing.route == "HUMAN_HANDOVER":
            transition_lead_status(
                db,
                lead,
                LeadStatus.HANDED_OVER,
                actor="routing_engine",
                reason=routing.handover_reason or "Routed to human review.",
            )
            review_row = create_human_review(
                db,
                lead=lead,
                reason=routing.handover_reason or "Human review required",
                previous_ai_decision=(
                    f"Score={scoring.score}/100, Category={scoring.category.value}, "
                    f"Confidence={scoring.confidence:.2f}"
                ),
                suggested_next_action=routing.suggested_next_action,
            )
        elif routing.followup_type:
            action_id = f"{normalized.event_id}:{routing.followup_type}"
            followup_row = send_automated_followup(
                db,
                lead=lead,
                action_id=action_id,
                followup_type=routing.followup_type,
                clarifying_questions=ext.clarifying_questions,
                simulate_failure=simulate_delivery_failure,
            )

        lead.updated_at = datetime.now(timezone.utc)
        mark_webhook_processed(db, normalized.event_id, normalized.source.value, lead.lead_id)

        if review_row:
            action_taken = f"human_review_created:#{review_row.id}"
        elif followup_row:
            action_taken = f"followup:{followup_row.followup_type} ({followup_row.delivery_status})"
        else:
            action_taken = f"route:{routing.route}"

        masked_model_output = {
            "service_required": ext.service_required,
            "service_clarity": ext.service_clarity,
            "budget": ext.budget,
            "budget_suitability": ext.budget_suitability,
            "timeline": ext.timeline,
            "timeline_urgency": ext.timeline_urgency,
            "decision_maker": ext.decision_maker,
            "decision_authority_level": ext.decision_authority_level,
            "buying_intent": ext.buying_intent,
            "important_requirements": ext.important_requirements,
            "missing_information": ext.missing_information,
            "clarifying_questions": ext.clarifying_questions,
            "prompt_injection_detected": ext.prompt_injection_detected,
            "sensitivity_flags": ext.sensitivity_flags,
        }

        write_audit_log(
            db,
            event_type="WORKFLOW_COMPLETED",
            actor="workflow_orchestrator",
            summary=(
                f"Completed workflow for {lead.lead_id}: model={qual_result.model_name}, "
                f"prompt={qual_result.prompt_version}, mode={qual_result.mode}, "
                f"route={routing.route}, category={scoring.category.value}."
            ),
            lead_id=lead.lead_id,
            model_name=qual_result.model_name,
            prompt_version=qual_result.prompt_version,
            qualification_mode=qual_result.mode,
            details={
                "model_name": qual_result.model_name,
                "prompt_version": qual_result.prompt_version,
                "qualification_mode": qual_result.mode,
                "input_reference": {
                    "event_id": normalized.event_id,
                    "source": normalized.source.value,
                    "external_id": normalized.external_id,
                    "masked_message": normalized.message,
                },
                "masked_model_output": masked_model_output,
                "scoring_decision": {
                    "score": scoring.score,
                    "category": scoring.category.value,
                    "confidence": scoring.confidence,
                    "signals": scoring.signals,
                    "requires_human_review": scoring.requires_human_review,
                },
                "routing_decision": routing.route,
                "action_taken": action_taken,
                "timestamp": lead.updated_at.isoformat(),
            },
        )
        db.commit()
        db.refresh(lead)
        if followup_row:
            db.refresh(followup_row)
        if review_row:
            db.refresh(review_row)

        return WorkflowExecutionResponse(
            lead=to_lead_schema(lead),
            duplicate_detected=duplicate_detected,
            idempotent_replay=False,
            qualification=qual_result,
            scoring=scoring,
            routing_action=routing.route,
            followup=to_followup_record(followup_row) if followup_row else None,
            human_review=to_human_review_record(review_row) if review_row else None,
            clarifying_questions=ext.clarifying_questions,
        )
    except Exception:
        db.rollback()
        raise
