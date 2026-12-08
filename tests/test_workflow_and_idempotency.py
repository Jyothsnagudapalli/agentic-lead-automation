"""Tests for idempotency, follow-up limits, error retry, booking confirmation, and JSON repair."""

from app.agents.qualification_agent import repair_malformed_json_payload
from app.database.tables import FollowUpTable
from app.models.schemas import (
    BookingConfirmationRequest,
    QualificationExtraction,
    WebsiteWebhookPayload,
)
from app.services.followup_service import (
    confirm_consultation_booking,
    retry_followup_delivery,
    send_automated_followup,
)
from app.services.normalizer import normalize_website_payload
from app.workflows.lead_workflow import process_normalized_lead
from app.database.tables import LeadTable


def test_webhook_idempotency_prevents_duplicate_lead_and_followup(db_session):
    payload = WebsiteWebhookPayload(
        submission_id="web-idem-999",
        name="Neha Kapoor",
        email="neha@kapoorlabs.com",
        enquiry_message="I am Founder at KapoorLabs. Need CRM automation, $22,000 budget, urgent this week, book a call.",
    )
    res1 = process_normalized_lead(db_session, normalize_website_payload(payload))
    res2 = process_normalized_lead(db_session, normalize_website_payload(payload))

    assert res1.idempotent_replay is False
    assert res2.idempotent_replay is True
    assert res1.lead.lead_id == res2.lead.lead_id
    assert db_session.query(LeadTable).count() == 1
    assert db_session.query(FollowUpTable).filter(FollowUpTable.lead_id == res1.lead.lead_id).count() == 1


def test_followup_max_two_limit_and_booking_confirmation(db_session):
    norm = normalize_website_payload(
        WebsiteWebhookPayload(
            submission_id="web-hot-booking-1",
            name="Sonia Verma",
            email="sonia@cloudpeak.io",
            enquiry_message="CTO at CloudPeak. Need cloud migration + AI workflow, $30,000 budget, urgent this week, schedule call.",
        )
    )
    res = process_normalized_lead(db_session, norm)
    assert res.lead.booking_status == "PROPOSED"
    assert res.lead.confirmed_meeting is None

    lead_row = db_session.query(LeadTable).filter(LeadTable.lead_id == res.lead.lead_id).first()
    # Second automated follow-up allowed (max 2)
    fu2 = send_automated_followup(db_session, lead_row, action_id="manual-fu-2", followup_type="WARM_CLARIFICATION", clarifying_questions=[])
    assert fu2 is not None
    # Third automated follow-up blocked
    fu3 = send_automated_followup(db_session, lead_row, action_id="manual-fu-3", followup_type="WARM_CLARIFICATION", clarifying_questions=[])
    assert fu3 is None

    # Explicit confirmation updates booking_status to CONFIRMED
    booked = confirm_consultation_booking(
        db_session,
        res.lead.lead_id,
        BookingConfirmationRequest(selected_slot=res.lead.proposed_slots[0], platform="Google Meet"),
    )
    db_session.commit()
    assert booked.booking_status == "CONFIRMED"


def test_delivery_failure_and_manual_retry(db_session):
    norm = normalize_website_payload(
        WebsiteWebhookPayload(
            submission_id="web-fail-1",
            name="Tarun Gill",
            email="tarun@gillops.com",
            enquiry_message="Looking for mobile app, $5,000 budget, next month launch, comparing vendors.",
        )
    )
    res = process_normalized_lead(db_session, norm, simulate_delivery_failure=True)
    assert res.followup is not None
    assert res.followup.delivery_status == "FAILED"

    retried = retry_followup_delivery(db_session, res.followup.id, force_success=True, actor="pytest")
    db_session.commit()
    assert retried.delivery_status == "SENT"


def test_malformed_llm_json_repair():
    raw = """```json
    {
      "customer_name": "Alice",
      "service_required": "AI Chatbot",
      "service_clarity": "CLEAR",
      "budget": "null",
      "budget_suitability": "invalid_enum_value",
      "timeline_urgency": "immediate",
      "decision_maker": true,
      "buying_intent": "strong",
      "important_requirements": ["Chatbot",],
    }
    ```"""
    repaired = repair_malformed_json_payload(raw)
    ext = QualificationExtraction.model_validate(repaired)
    assert ext.customer_name == "Alice"
    assert ext.budget is None
    assert ext.service_clarity == "clear"
    assert ext.budget_suitability == "unknown"


def test_gemini_path_structured_output_and_timeout_fallback(monkeypatch):
    import json
    from app.agents import qualification_agent

    monkeypatch.setenv("GEMINI_API_KEY", "mock-key-for-unit-test")

    mock_json = json.dumps(
        {
            "customer_name": "Priya Nair",
            "service_required": "AI Support Bot",
            "service_clarity": "clear",
            "budget": "$25,000",
            "budget_suitability": "high",
            "timeline": "This week",
            "timeline_urgency": "immediate",
            "decision_maker": True,
            "decision_authority_level": "decision_maker",
            "buying_intent": "strong",
            "important_requirements": ["AI Support Bot"],
            "missing_information": [],
            "clarifying_questions": [],
            "prompt_injection_detected": False,
            "sensitivity_flags": [],
        }
    )
    monkeypatch.setattr(
        qualification_agent,
        "_call_gemini_raw",
        lambda **kwargs: (mock_json, 1000),
    )

    norm = normalize_website_payload(
        WebsiteWebhookPayload(
            submission_id="mock-gemini-1",
            name="Priya Nair",
            email="priya@example.com",
            enquiry_message="Founder at ExampleCo, need AI support bot this week, $25k budget.",
        )
    )
    res = qualification_agent.qualify_lead(norm, prompt_version="v2")
    assert res.mode == "gemini"
    assert res.estimated_tokens == 1000
    assert res.estimated_cost_usd > 0
    assert res.extraction.service_clarity == "clear"

    # Now simulate Gemini API timeout -> should safely fall back to deterministic_fallback
    def _raise_timeout(**kwargs):
        raise TimeoutError("Simulated Gemini timeout")

    monkeypatch.setattr(qualification_agent, "_call_gemini_raw", _raise_timeout)
    fallback_res = qualification_agent.qualify_lead(norm, prompt_version="v2")
    assert fallback_res.mode == "deterministic_fallback"
    assert fallback_res.error_message is not None
    assert "timeout" in fallback_res.error_message.lower()
