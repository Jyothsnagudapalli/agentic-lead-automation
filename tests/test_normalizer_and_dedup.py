"""Tests for channel payload normalization and cross-channel deduplication."""

from app.models.schemas import InstagramWebhookPayload, WebsiteWebhookPayload
from app.services.deduplication import find_duplicate_lead
from app.services.normalizer import (
    normalize_email,
    normalize_instagram_payload,
    normalize_phone,
    normalize_website_payload,
)
from app.workflows.lead_workflow import process_normalized_lead


def test_email_and_phone_normalization():
    assert normalize_email("  Alice.Smith@Example.COM ") == "alice.smith@example.com"
    assert normalize_email("not-an-email") is None
    assert normalize_phone("9845012345") == "+919845012345"
    assert normalize_phone("+91 98450 12345") == "+919845012345"


def test_cross_channel_deduplication_by_email_and_phone(db_session):
    web = normalize_website_payload(
        WebsiteWebhookPayload(
            submission_id="web-dup-1",
            name="Riya Sen",
            email="riya@acme.io",
            phone="+91 98100 11223",
            company="Acme Tech",
            enquiry_message="Need a custom CRM web app, budget $20,000, I am CTO, urgent this week.",
        )
    )
    res1 = process_normalized_lead(db_session, web)

    ig = normalize_instagram_payload(
        InstagramWebhookPayload(
            instagram_user_id="ig_riya_88",
            username="riya_acme",
            message_id="ig-dup-2",
            email="RIYA@ACME.IO",
            message_text="Following up on Instagram too — please schedule call.",
        )
    )
    res2 = process_normalized_lead(db_session, ig)

    assert res2.duplicate_detected is True
    assert res2.idempotent_replay is False
    assert res2.lead.lead_id == res1.lead.lead_id


def test_same_name_without_matching_contact_is_not_merged(db_session):
    lead1 = normalize_website_payload(
        WebsiteWebhookPayload(
            submission_id="web-name-1",
            name="Rahul Sharma",
            email="rahul1@alpha.com",
            enquiry_message="Looking for a website, $15k budget, urgent this week, Founder.",
        )
    )
    lead2 = normalize_website_payload(
        WebsiteWebhookPayload(
            submission_id="web-name-2",
            name="Rahul Sharma",
            email="rahul2@beta.com",
            enquiry_message="Looking for a mobile app, $15k budget, urgent this week, Founder.",
        )
    )
    r1 = process_normalized_lead(db_session, lead1)
    r2 = process_normalized_lead(db_session, lead2)

    assert r2.duplicate_detected is False
    assert r1.lead.lead_id != r2.lead.lead_id

    # Verify find_duplicate_lead returns None for third Rahul Sharma with no shared email/phone
    lead3 = normalize_website_payload(
        WebsiteWebhookPayload(
            submission_id="web-name-3",
            name="Rahul Sharma",
            email="rahul3@gamma.com",
            enquiry_message="Hi",
        )
    )
    dup, _ = find_duplicate_lead(db_session, lead3)
    assert dup is None
