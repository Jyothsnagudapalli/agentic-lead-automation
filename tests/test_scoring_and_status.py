"""Tests for deterministic scoring engine, confidence independence, and status transitions."""

import pytest

from app.agents.scoring_engine import score_lead
from app.models.schemas import LeadCategory, LeadStatus, QualificationExtraction, WebsiteWebhookPayload
from app.security.guardrails import GuardrailAssessment
from app.services.normalizer import normalize_website_payload
from app.workflows.lead_workflow import process_normalized_lead
from app.workflows.routing import InvalidStatusTransitionError, transition_lead_status
from app.database.tables import LeadTable


def test_missing_information_gets_zero_points_and_low_confidence():
    ext = QualificationExtraction(
        service_clarity="none",
        budget_suitability="unknown",
        timeline_urgency="unknown",
        decision_authority_level="unknown",
        buying_intent="unknown",
        missing_information=["service_required", "budget", "timeline", "decision_maker"],
    )
    res = score_lead(ext, "Hi", GuardrailAssessment(), qualification_mode="gemini")
    assert res.score == 0
    assert res.category == LeadCategory.COLD
    assert res.confidence < 0.60
    assert res.requires_human_review is True


def test_complete_cold_lead_has_high_confidence_unlike_score():
    ext = QualificationExtraction(
        service_required="AI Chatbot",
        service_clarity="partial",
        budget="Zero budget",
        budget_suitability="low",
        timeline="No rush",
        timeline_urgency="exploratory",
        decision_maker=False,
        decision_authority_level="non_decision_maker",
        buying_intent="low",
        missing_information=[],
    )
    res = score_lead(
        ext,
        "I am a student working on a college assignment with zero budget and no rush.",
        GuardrailAssessment(),
        qualification_mode="gemini",
    )
    assert res.score < 40
    assert res.category == LeadCategory.COLD
    assert res.confidence >= 0.80
    assert res.requires_human_review is False


def test_status_transition_validation_blocks_invalid_transitions(db_session):
    norm = normalize_website_payload(
        WebsiteWebhookPayload(
            submission_id="web-status-1",
            name="Opt Out User",
            email="optout@example.com",
            enquiry_message="STOP messaging me and unsubscribe.",
        )
    )
    res = process_normalized_lead(db_session, norm)
    assert res.lead.status == LeadStatus.OPTED_OUT.value

    lead_row = db_session.query(LeadTable).filter(LeadTable.lead_id == res.lead.lead_id).first()
    with pytest.raises(InvalidStatusTransitionError):
        transition_lead_status(db_session, lead_row, LeadStatus.SCORED, actor="test", reason="Invalid test")
