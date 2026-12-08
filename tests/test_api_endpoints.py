"""End-to-end FastAPI endpoint tests."""


def test_fastapi_webhooks_crm_review_error_and_settings(client):
    health = client.get("/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"

    # 1. Website HOT lead
    res_web = client.post(
        "/webhook/website",
        json={
            "submission_id": "api-web-1",
            "name": "Devika Menon",
            "email": "devika@fincore.in",
            "company": "FinCore",
            "enquiry_message": "Founder at FinCore. Need AI chatbot + CRM automation urgently this week. Budget $25,000. Let's book a call.",
        },
    )
    assert res_web.status_code == 200
    web_data = res_web.json()
    lead_id = web_data["lead"]["lead_id"]
    assert web_data["scoring"]["category"] == "HOT"
    assert web_data["routing_action"] == "HOT_BOOKING"

    # 2. Confirm booking
    book_res = client.post(
        f"/api/leads/{lead_id}/book",
        json={"selected_slot": "Tomorrow 10:00 UTC", "platform": "Microsoft Teams"},
    )
    assert book_res.status_code == 200
    assert book_res.json()["booking_status"] == "CONFIRMED"

    # 3. Instagram low-confidence lead -> Human Review
    res_ig = client.post(
        "/webhook/instagram",
        json={
            "instagram_user_id": "ig_api_2",
            "username": "vague_lead",
            "message_id": "ig-api-msg-2",
            "message_text": "Need software help",
        },
    )
    assert res_ig.status_code == 200
    ig_data = res_ig.json()
    assert ig_data["routing_action"] == "HUMAN_HANDOVER"
    review_id = ig_data["human_review"]["id"]

    # 4. Human Review Override
    ovr = client.post(
        f"/api/human-review/{review_id}/action",
        json={
            "action": "OVERRIDE",
            "override_category": "WARM",
            "override_reason": "Known prospect from conference",
            "assigned_owner": "Priya S.",
        },
    )
    assert ovr.status_code == 200
    assert ovr.json()["review_status"] == "OVERRIDDEN"

    # 5. Simulated delivery failure -> Error queue -> Controlled retry
    res_fail = client.post(
        "/webhook/website?simulate_delivery_failure=true",
        json={
            "submission_id": "api-web-fail-3",
            "name": "Ravi Kumar",
            "email": "ravi@logitech.in",
            "enquiry_message": "Need custom website in next month, moderate budget $4,500.",
        },
    )
    assert res_fail.status_code == 200
    errors = client.get("/api/errors?status=PENDING").json()
    assert len(errors) == 1
    retry_res = client.post(f"/api/errors/{errors[0]['id']}/retry?force_success=true")
    assert retry_res.status_code == 200
    assert retry_res.json()["processing_status"] == "RESOLVED"

    # 6. Overview & Settings (never expose API keys)
    ov = client.get("/api/overview").json()
    assert ov["total_leads"] == 3

    settings = client.get("/api/settings").json()
    assert "gemini_api_key" not in settings
    assert "gemini_model" in settings

    # 7. Gemini connection diagnostic endpoint works cleanly in fallback mode when unset
    probe_res = client.post("/api/settings/test-gemini")
    assert probe_res.status_code == 200
    probe_json = probe_res.json()
    assert "mode" in probe_json
    assert "extraction" in probe_json
