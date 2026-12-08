"""FastAPI backend application for LeadFlow AI."""

import json
import logging
from contextlib import asynccontextmanager
from datetime import datetime, timezone

from fastapi import Depends, FastAPI, HTTPException, Query
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database.db import get_db, init_db
from app.database.tables import AuditLogTable, ErrorQueueTable, FollowUpTable, LeadTable
from app.models.schemas import (
    BookingConfirmationRequest,
    FollowUpRetryRequest,
    HumanReviewActionRequest,
    InstagramWebhookPayload,
    LeadStatus,
    WebsiteWebhookPayload,
    WorkflowExecutionResponse,
)
from app.services.crm_service import (
    get_lead_detail,
    get_overview_metrics,
    list_leads,
    to_followup_record,
    to_human_review_record,
    to_lead_schema,
    write_audit_log,
)
from app.services.error_service import list_errors, record_error, to_error_record
from app.services.followup_service import confirm_consultation_booking, retry_followup_delivery
from app.services.handover_service import apply_human_review_action, list_human_reviews
from app.services.normalizer import normalize_instagram_payload, normalize_website_payload
from app.workflows.lead_workflow import process_normalized_lead
from app.workflows.routing import transition_lead_status

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger("leadflow.api")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    yield


app = FastAPI(
    title="LeadFlow AI – Agentic Lead Automation API",
    version="1.0.0",
    description="Capture, normalize, qualify, score, route, and audit incoming leads from Instagram and Website.",
    lifespan=lifespan,
)


@app.get("/health")
def health_check() -> dict:
    settings = get_settings()
    return {
        "status": "ok",
        "llm_mode": "gemini" if settings.is_llm_configured else "deterministic_fallback",
        "prompt_version": settings.prompt_version,
    }


@app.post("/webhook/instagram", response_model=WorkflowExecutionResponse)
def ingest_instagram_webhook(
    payload: InstagramWebhookPayload,
    simulate_delivery_failure: bool = Query(default=False),
    prompt_version: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> WorkflowExecutionResponse:
    """Capture and process an Instagram lead webhook event."""
    normalized = normalize_instagram_payload(payload)
    try:
        return process_normalized_lead(
            db=db,
            normalized=normalized,
            prompt_version=prompt_version,
            simulate_delivery_failure=simulate_delivery_failure,
        )
    except Exception as exc:
        logger.exception("Unhandled error processing Instagram webhook %s", normalized.event_id)
        record_error(
            db,
            error_type="WEBHOOK_PROCESSING_ERROR",
            error_description=str(exc),
            webhook_event_id=normalized.event_id,
            payload=payload.model_dump(mode="json"),
        )
        db.commit()
        raise HTTPException(status_code=500, detail="Failed to process Instagram webhook.") from exc


@app.post("/webhook/website", response_model=WorkflowExecutionResponse)
def ingest_website_webhook(
    payload: WebsiteWebhookPayload,
    simulate_delivery_failure: bool = Query(default=False),
    prompt_version: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> WorkflowExecutionResponse:
    """Capture and process a Website enquiry webhook event."""
    normalized = normalize_website_payload(payload)
    try:
        return process_normalized_lead(
            db=db,
            normalized=normalized,
            prompt_version=prompt_version,
            simulate_delivery_failure=simulate_delivery_failure,
        )
    except Exception as exc:
        logger.exception("Unhandled error processing Website webhook %s", normalized.event_id)
        record_error(
            db,
            error_type="WEBHOOK_PROCESSING_ERROR",
            error_description=str(exc),
            webhook_event_id=normalized.event_id,
            payload=payload.model_dump(mode="json"),
        )
        db.commit()
        raise HTTPException(status_code=500, detail="Failed to process Website webhook.") from exc


@app.get("/api/overview")
def api_overview(db: Session = Depends(get_db)) -> dict:
    return get_overview_metrics(db)


@app.get("/api/leads")
def api_list_leads(
    search: str | None = Query(default=None),
    category: str | None = Query(default=None),
    status: str | None = Query(default=None),
    source: str | None = Query(default=None),
    limit: int = Query(default=200, ge=1, le=500),
    db: Session = Depends(get_db),
) -> list[dict]:
    leads = list_leads(db, search=search, category=category, status=status, source=source, limit=limit)
    return [lead.model_dump(mode="json") for lead in leads]


@app.get("/api/leads/{lead_id}")
def api_get_lead(lead_id: str, db: Session = Depends(get_db)) -> dict:
    detail = get_lead_detail(db, lead_id)
    if not detail:
        raise HTTPException(status_code=404, detail=f"Lead {lead_id} not found.")
    return detail


@app.post("/api/leads/{lead_id}/book")
def api_confirm_booking(
    lead_id: str,
    req: BookingConfirmationRequest,
    db: Session = Depends(get_db),
) -> dict:
    try:
        lead = confirm_consultation_booking(db, lead_id, req)
        db.commit()
        db.refresh(lead)
        return to_lead_schema(lead).model_dump(mode="json")
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/leads/{lead_id}/opt-out")
def api_opt_out_lead(lead_id: str, db: Session = Depends(get_db)) -> dict:
    lead = db.query(LeadTable).filter(LeadTable.lead_id == lead_id).first()
    if not lead:
        raise HTTPException(status_code=404, detail=f"Lead {lead_id} not found.")
    lead.opt_out = True
    if LeadStatus(lead.status) != LeadStatus.OPTED_OUT:
        transition_lead_status(
            db,
            lead,
            LeadStatus.OPTED_OUT,
            actor="operator",
            reason="Lead manually marked as opted out.",
        )
    lead.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(lead)
    return to_lead_schema(lead).model_dump(mode="json")


@app.post("/api/followups/{followup_id}/retry")
def api_retry_followup(
    followup_id: int,
    req: FollowUpRetryRequest,
    db: Session = Depends(get_db),
) -> dict:
    try:
        followup = retry_followup_delivery(
            db,
            followup_id=followup_id,
            force_success=req.force_success,
            actor=req.actor,
        )
        db.commit()
        db.refresh(followup)
        return to_followup_record(followup).model_dump(mode="json")
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/human-review")
def api_list_human_reviews(
    status: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> list[dict]:
    reviews = list_human_reviews(db, status=status)
    results = []
    for r in reviews:
        item = to_human_review_record(r).model_dump(mode="json")
        if r.lead:
            item["lead_summary"] = {
                "name": r.lead.name,
                "source": r.lead.source,
                "email": r.lead.email,
                "company": r.lead.company,
                "message": r.lead.message,
                "lead_score": r.lead.lead_score,
                "lead_category": r.lead.lead_category,
                "confidence": r.lead.confidence,
                "status": r.lead.status,
                "owner": r.lead.owner,
            }
        results.append(item)
    return results


@app.post("/api/human-review/{review_id}/action")
def api_human_review_action(
    review_id: int,
    req: HumanReviewActionRequest,
    db: Session = Depends(get_db),
) -> dict:
    try:
        review = apply_human_review_action(db, review_id, req)
        db.commit()
        db.refresh(review)
        return to_human_review_record(review).model_dump(mode="json")
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/errors")
def api_list_errors(
    status: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> list[dict]:
    return [e.model_dump(mode="json") for e in list_errors(db, status=status)]


@app.post("/api/errors/{error_id}/retry")
def api_retry_error_task(
    error_id: int,
    force_success: bool = Query(default=True),
    db: Session = Depends(get_db),
) -> dict:
    entry = db.query(ErrorQueueTable).filter(ErrorQueueTable.id == error_id).first()
    if not entry:
        raise HTTPException(status_code=404, detail=f"Error task {error_id} not found.")
    if entry.processing_status == "RESOLVED":
        return to_error_record(entry).model_dump(mode="json")
    if entry.retry_count >= entry.max_retries:
        entry.processing_status = "EXHAUSTED"
        db.commit()
        raise HTTPException(status_code=400, detail="Retry limit exhausted; manual intervention required.")

    entry.retry_count += 1
    entry.last_attempt = datetime.now(timezone.utc)
    entry.processing_status = "RETRYING"

    try:
        payload = json.loads(entry.payload_json or "{}")
    except json.JSONDecodeError:
        payload = {}

    if entry.error_type == "FOLLOWUP_DELIVERY_FAILED" and payload.get("followup_id"):
        followup_id = int(payload["followup_id"])
        followup = db.query(FollowUpTable).filter(FollowUpTable.id == followup_id).first()
        if followup:
            if followup.delivery_status == "SENT":
                entry.processing_status = "RESOLVED"
            elif followup.lead and followup.lead.opt_out:
                followup.delivery_status = "CANCELLED"
                followup.last_error = "Suppressed due to lead opt-out."
                entry.processing_status = "EXHAUSTED"
            else:
                updated_fu = retry_followup_delivery(
                    db,
                    followup_id=followup_id,
                    force_success=force_success,
                    actor="error_queue_retry",
                )
                if updated_fu.delivery_status == "SENT":
                    entry.processing_status = "RESOLVED"
                elif entry.retry_count >= entry.max_retries:
                    entry.processing_status = "EXHAUSTED"
                else:
                    entry.processing_status = "PENDING"
        else:
            entry.processing_status = "EXHAUSTED"
    else:
        # Other recoverable tasks marked resolved on controlled retry if force_success
        entry.processing_status = "RESOLVED" if force_success else (
            "EXHAUSTED" if entry.retry_count >= entry.max_retries else "PENDING"
        )

    write_audit_log(
        db,
        event_type="ERROR_RETRIED",
        actor="operator",
        summary=f"Retried error #{entry.id} ({entry.error_type}); status={entry.processing_status}.",
        lead_id=entry.lead_id,
        details={"error_id": entry.id, "retry_count": entry.retry_count, "status": entry.processing_status},
    )
    db.commit()
    db.refresh(entry)
    return to_error_record(entry).model_dump(mode="json")


@app.get("/api/audit-logs")
def api_audit_logs(limit: int = Query(default=100, ge=1, le=500), db: Session = Depends(get_db)) -> list[dict]:
    rows = db.query(AuditLogTable).order_by(AuditLogTable.created_at.desc()).limit(limit).all()
    return [
        {
            "id": r.id,
            "lead_id": r.lead_id,
            "event_type": r.event_type,
            "actor": r.actor,
            "model_name": r.model_name,
            "prompt_version": r.prompt_version,
            "qualification_mode": r.qualification_mode,
            "summary": r.summary,
            "details": json.loads(r.details_json or "{}"),
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in rows
    ]


@app.get("/api/settings")
def api_settings() -> dict:
    return get_settings().safe_summary()


@app.post("/api/settings/test-gemini")
def api_test_gemini() -> dict:
    from app.agents.qualification_agent import test_gemini_connection

    return test_gemini_connection()
