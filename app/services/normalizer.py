"""Lead capture normalization for Instagram and Website channels."""

import re
from datetime import datetime, timezone

import phonenumbers

from app.models.schemas import (
    InstagramWebhookPayload,
    LeadSource,
    NormalizedLeadInput,
    WebsiteWebhookPayload,
)

EMAIL_FINDER = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
PHONE_FINDER = re.compile(r"(?<!\w)(?:\+?\d[\d\s().-]{7,}\d)(?!\w)")


def normalize_email(email: str | None) -> str | None:
    """Normalize email to lowercase stripped string or None."""
    if not email:
        return None
    cleaned = email.strip().lower()
    return cleaned if EMAIL_FINDER.fullmatch(cleaned) else None


def normalize_phone(phone: str | None, default_region: str = "IN") -> str | None:
    """Normalize phone numbers to E.164 where possible, else clean digit representation."""
    if not phone:
        return None
    raw = phone.strip()
    if not raw:
        return None
    try:
        parsed = phonenumbers.parse(raw, default_region if not raw.startswith("+") else None)
        if phonenumbers.is_possible_number(parsed):
            return phonenumbers.format_number(parsed, phonenumbers.PhoneNumberFormat.E164)
    except phonenumbers.NumberParseException:
        pass

    digits = re.sub(r"\D", "", raw)
    if len(digits) < 7:
        return None
    if len(digits) == 10:
        return f"+91{digits}"
    return f"+{digits}" if not raw.startswith("+") else f"+{digits}"


def extract_inline_contacts(message: str) -> tuple[str | None, str | None]:
    """Extract email and phone embedded inside a free-text message if present."""
    email_match = EMAIL_FINDER.search(message or "")
    phone_match = PHONE_FINDER.search(message or "")
    email = normalize_email(email_match.group(0)) if email_match else None
    phone = normalize_phone(phone_match.group(0)) if phone_match else None
    return email, phone


def _clean_text(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = " ".join(value.strip().split())
    return cleaned or None


def normalize_instagram_payload(payload: InstagramWebhookPayload) -> NormalizedLeadInput:
    """Normalize an Instagram webhook payload into the common lead input structure."""
    inline_email, inline_phone = extract_inline_contacts(payload.message_text)
    email = normalize_email(payload.email) or inline_email
    phone = normalize_phone(payload.phone) or inline_phone
    name = _clean_text(payload.name) or _clean_text(payload.username)
    timestamp = payload.timestamp or datetime.now(timezone.utc)
    if timestamp.tzinfo is None:
        timestamp = timestamp.replace(tzinfo=timezone.utc)

    return NormalizedLeadInput(
        source=LeadSource.INSTAGRAM,
        external_id=payload.instagram_user_id.strip(),
        event_id=f"instagram:{payload.message_id.strip()}",
        name=name,
        username=_clean_text(payload.username),
        email=email,
        phone=phone,
        company=_clean_text(payload.company),
        location=_clean_text(payload.location),
        message=payload.message_text.strip(),
        timestamp=timestamp,
    )


def normalize_website_payload(payload: WebsiteWebhookPayload) -> NormalizedLeadInput:
    """Normalize a Website enquiry form payload into the common lead input structure."""
    inline_email, inline_phone = extract_inline_contacts(payload.enquiry_message)
    email = normalize_email(payload.email) or inline_email
    phone = normalize_phone(payload.phone) or inline_phone
    timestamp = payload.timestamp or datetime.now(timezone.utc)
    if timestamp.tzinfo is None:
        timestamp = timestamp.replace(tzinfo=timezone.utc)

    return NormalizedLeadInput(
        source=LeadSource.WEBSITE,
        external_id=payload.submission_id.strip(),
        event_id=f"website:{payload.submission_id.strip()}",
        name=_clean_text(payload.name),
        username=None,
        email=email,
        phone=phone,
        company=_clean_text(payload.company),
        location=_clean_text(payload.location),
        message=payload.enquiry_message.strip(),
        timestamp=timestamp,
    )
