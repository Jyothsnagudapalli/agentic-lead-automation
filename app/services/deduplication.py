"""Duplicate detection and webhook idempotency service."""

import json
import re

from sqlalchemy.orm import Session

from app.database.tables import LeadTable, ProcessedWebhookTable
from app.models.schemas import NormalizedLeadInput


def is_webhook_processed(db: Session, event_id: str) -> ProcessedWebhookTable | None:
    """Return existing processed webhook record if event_id was already handled."""
    return (
        db.query(ProcessedWebhookTable)
        .filter(ProcessedWebhookTable.event_id == event_id)
        .first()
    )


def mark_webhook_processed(db: Session, event_id: str, source: str, lead_id: str) -> None:
    """Persist processed webhook event_id for idempotency."""
    existing = is_webhook_processed(db, event_id)
    if existing:
        return
    record = ProcessedWebhookTable(
        event_id=event_id,
        source=source,
        lead_id=lead_id,
        status="PROCESSED",
    )
    db.add(record)


def _phone_suffix(phone: str | None) -> str | None:
    if not phone:
        return None
    digits = re.sub(r"\D", "", phone)
    return digits[-10:] if len(digits) >= 10 else digits


def find_duplicate_lead(db: Session, normalized: NormalizedLeadInput) -> tuple[LeadTable | None, str | None]:
    """
    Find an existing matching lead using:
    1. Normalized email
    2. Normalized phone (E.164 exact or 10-digit suffix)
    3. Channel-specific external identifier (source + external_id)

    Never matches on customer name alone.
    """
    if normalized.email:
        by_email = (
            db.query(LeadTable)
            .filter(LeadTable.email == normalized.email)
            .first()
        )
        if by_email:
            return by_email, "matched_normalized_email"

    if normalized.phone:
        by_phone = (
            db.query(LeadTable)
            .filter(LeadTable.phone == normalized.phone)
            .first()
        )
        if by_phone:
            return by_phone, "matched_normalized_phone"

        suffix = _phone_suffix(normalized.phone)
        if suffix and len(suffix) == 10:
            candidates = db.query(LeadTable).filter(LeadTable.phone.isnot(None)).all()
            for candidate in candidates:
                if _phone_suffix(candidate.phone) == suffix:
                    return candidate, "matched_phone_suffix"

    # Channel-specific external identifier (for Instagram returning user IDs, etc.)
    by_channel = (
        db.query(LeadTable)
        .filter(
            LeadTable.source == normalized.source.value,
            LeadTable.external_id == normalized.external_id,
        )
        .first()
    )
    if by_channel:
        return by_channel, "matched_channel_external_id"

    # Also check cross-stored channel_ids_json in case lead originated on another channel
    all_leads = db.query(LeadTable).all()
    for lead in all_leads:
        try:
            channel_ids = json.loads(lead.channel_ids_json or "{}")
        except json.JSONDecodeError:
            channel_ids = {}
        ids_for_source = channel_ids.get(normalized.source.value, [])
        if normalized.external_id in ids_for_source:
            return lead, "matched_linked_channel_id"

    return None, None


def record_channel_id(lead: LeadTable, source: str, external_id: str) -> None:
    """Attach channel-specific external_id to lead.channel_ids_json."""
    try:
        channel_ids = json.loads(lead.channel_ids_json or "{}")
    except json.JSONDecodeError:
        channel_ids = {}
    existing_list = channel_ids.get(source, [])
    if external_id not in existing_list:
        existing_list.append(external_id)
    channel_ids[source] = existing_list
    lead.channel_ids_json = json.dumps(channel_ids)
