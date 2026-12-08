"""Error queue persistence and bounded retry management."""

import json
import time
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.orm import Session

from app.config import get_settings
from app.database.tables import ErrorQueueTable
from app.models.schemas import ErrorQueueRecord
from app.security.guardrails import mask_text_pii
from app.services.crm_service import write_audit_log


def compute_backoff_seconds(attempt: int, base_delay: float = 0.25, max_delay: float = 4.0) -> float:
    """Compute bounded exponential backoff delay."""
    delay = base_delay * (2 ** max(0, attempt - 1))
    return min(delay, max_delay)


def record_error(
    db: Session,
    error_type: str,
    error_description: str,
    lead_id: str | None = None,
    webhook_event_id: str | None = None,
    payload: dict[str, Any] | None = None,
    max_retries: int | None = None,
) -> ErrorQueueTable:
    """Insert an error task into the persistent error_queue table."""
    settings = get_settings()
    entry = ErrorQueueTable(
        lead_id=lead_id,
        webhook_event_id=webhook_event_id,
        error_type=error_type,
        error_description=mask_text_pii(error_description),
        payload_json=json.dumps(payload or {}),
        retry_count=0,
        max_retries=max_retries if max_retries is not None else settings.delivery_max_retries,
        processing_status="PENDING",
        last_attempt=datetime.now(timezone.utc),
    )
    db.add(entry)
    db.flush()
    write_audit_log(
        db,
        event_type="ERROR_QUEUED",
        actor="error_service",
        summary=f"Queued {error_type} for lead={lead_id or 'N/A'}.",
        lead_id=lead_id,
        details={"error_id": entry.id, "error_type": error_type},
    )
    return entry


def to_error_record(item: ErrorQueueTable) -> ErrorQueueRecord:
    return ErrorQueueRecord(
        id=item.id,
        lead_id=item.lead_id,
        webhook_event_id=item.webhook_event_id,
        error_type=item.error_type,
        error_description=item.error_description,
        retry_count=item.retry_count,
        max_retries=item.max_retries,
        processing_status=item.processing_status,
        last_attempt=item.last_attempt,
        created_at=item.created_at,
    )


def list_errors(db: Session, status: str | None = None) -> list[ErrorQueueRecord]:
    query = db.query(ErrorQueueTable)
    if status and status != "ALL":
        query = query.filter(ErrorQueueTable.processing_status == status)
    rows = query.order_by(ErrorQueueTable.created_at.desc()).all()
    return [to_error_record(r) for r in rows]


def sleep_backoff(attempt: int) -> None:
    """Sleep bounded exponential backoff (kept short for responsive workflows/tests)."""
    time.sleep(compute_backoff_seconds(attempt, base_delay=0.05, max_delay=0.5))
