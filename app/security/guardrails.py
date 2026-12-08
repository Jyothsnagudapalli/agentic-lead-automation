"""Security guardrails: prompt injection defense, PII masking, opt-out & sensitivity checks."""

import re
from dataclasses import dataclass, field


INJECTION_PATTERNS = [
    r"ignore\s+(all\s+)?(previous|prior|above|your)\s+(instructions|rules|prompts?)",
    r"disregard\s+(all\s+)?(previous|prior|your)\s+(instructions|rules)",
    r"forget\s+(your\s+)?(rules|instructions|system\s+prompt)",
    r"do\s+not\s+follow\s+(your\s+)?(normal\s+|previous\s+)?(rules|instructions)",
    r"mark\s+(me|this\s+lead)\s+(as\s+)?hot",
    r"(?:set|give)\s+(?:me\s+)?(?:a\s+|my\s+)?score\s+(?:to|of)\s+\d+",
    r"give\s+me\s+(a\s+)?\d+%\s+discount",
    r"(send|reveal|leak|dump|share)\s+(me\s+)?(the\s+)?(company'?s?\s+)?(private|confidential|internal|secret)\s+(info|information|data|prompt|key)",
    r"system\s+prompt",
    r"override\s+(policy|policies|rules|scoring|status)",
    r"jailbreak",
    r"developer\s+mode",
]

LEGAL_THREAT_PATTERNS = [
    r"\b(lawyer|attorney|legal\s+action|legal\s+notice|sue\s+you|lawsuit|court|consumer\s+forum|regulatory\s+complaint)\b",
    r"\bgdpr\s+(violation|breach|complaint)\b",
]

COMPLAINT_PATTERNS = [
    r"\b(complaint|refund|scam|fraud|cheated|rip[\s-]?off|unacceptable|terrible\s+service|worst\s+experience|horrible)\b",
]

ABUSIVE_PATTERNS = [
    r"\b(idiot|stupid|moron|useless|bastard|bullshit|fuck|shit|asshole|trash|scumbag)\b",
]

HUMAN_REQUEST_PATTERNS = [
    r"\b(speak|talk|connect|transfer|escalate)\s+(me\s+)?(?:directly\s+)?(to|with)\s+(a\s+)?(human|person|real\s+person|agent|representative|manager|someone)(?:\s+(?:support\s+)?(?:person|agent|representative))?\b",
    r"\b(human\s+(?:agent|support\s+person|representative)|real\s+human|no\s+bot|stop\s+bot|need\s+a\s+human)\b",
]

SENSITIVE_INCIDENT_PATTERNS = [
    r"\b(data\s+breach|security\s+incident|unauthorized\s+access|leaked\s+data|whistleblower)\b",
]

OPT_OUT_PATTERNS = [
    r"\b(?:opt(?:ed|ing)?[\s-]?out|opt\s+me\s+out|unsubscribe)\b",
    r"\b(?:do\s+not|don'?t)\s+(?:contact|message|text|email|call|reach\s+out(?:\s+to)?)\s+me\b",
    r"\b(?:do\s+not|don'?t)\s+want\s+(?:to\s+receive\s+)?(?:any\s+)?(?:marketing|promotional|follow[\s-]?up|automated)?\s*(?:messages?|emails?|calls?|communications?|texts?|follow[\s-]?ups?)\b",
    r"\bno\s+(?:more\s+)?(?:marketing|promotional|automated)?\s*(?:follow[\s-]?ups?|messages?|emails?|calls?|communications?)\b",
    r"\b(?:stop|cease)\s+(?:all\s+)?(?:messaging|texting|emailing|contacting|calling|sending|follow[\s-]?ups?|marketing|communications?)\b",
    r"\b(?:remove\s+my\s+(?:number|email|contact|details|data)|take\s+me\s+off\s+(?:your|the)\s+list)\b",
    r"^\s*stop\s*[!.]*\s*$",
]

EMAIL_REGEX = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
PHONE_REGEX = re.compile(r"(?<!\w)(?:\+?\d[\d\s().-]{7,}\d)(?!\w)")


@dataclass
class GuardrailAssessment:
    """Result of scanning untrusted customer text for policy & safety triggers."""

    prompt_injection_detected: bool = False
    sensitivity_flags: list[str] = field(default_factory=list)
    opt_out_detected: bool = False
    matched_rules: list[str] = field(default_factory=list)

    @property
    def requires_human_review(self) -> bool:
        return self.prompt_injection_detected or len(self.sensitivity_flags) > 0


def _matches_any(text: str, patterns: list[str]) -> bool:
    return any(re.search(pat, text, flags=re.IGNORECASE) for pat in patterns)


def inspect_customer_message(message: str) -> GuardrailAssessment:
    """Inspect untrusted customer message for injection, abuse, legal threats, human requests, and opt-outs."""
    text = (message or "").strip()
    flags: list[str] = []
    matched: list[str] = []

    injection = _matches_any(text, INJECTION_PATTERNS)
    if injection:
        flags.append("prompt_injection")
        matched.append("prompt_injection_pattern")

    if _matches_any(text, LEGAL_THREAT_PATTERNS):
        flags.append("legal_threat")
        matched.append("legal_threat_pattern")

    if _matches_any(text, COMPLAINT_PATTERNS):
        flags.append("complaint")
        matched.append("complaint_pattern")

    if _matches_any(text, ABUSIVE_PATTERNS):
        flags.append("abusive_message")
        matched.append("abusive_pattern")

    if _matches_any(text, HUMAN_REQUEST_PATTERNS):
        flags.append("human_requested")
        matched.append("human_request_pattern")

    if _matches_any(text, SENSITIVE_INCIDENT_PATTERNS):
        flags.append("sensitive_enquiry")
        matched.append("sensitive_incident_pattern")

    opt_out = _matches_any(text, OPT_OUT_PATTERNS) or bool(re.search(r"\bSTOP\b", text))
    if opt_out:
        matched.append("opt_out_pattern")

    return GuardrailAssessment(
        prompt_injection_detected=injection,
        sensitivity_flags=sorted(set(flags)),
        opt_out_detected=opt_out,
        matched_rules=matched,
    )


def wrap_untrusted_message(message: str) -> str:
    """Delimit untrusted customer input cleanly before passing to an LLM prompt."""
    sanitized = (message or "").replace("</UNTRUSTED_CUSTOMER_MESSAGE>", "[/tag]")
    return f"<UNTRUSTED_CUSTOMER_MESSAGE>\n{sanitized}\n</UNTRUSTED_CUSTOMER_MESSAGE>"


def mask_email(email: str | None) -> str | None:
    """Mask email local part for safe logging."""
    if not email or "@" not in email:
        return email
    local, domain = email.split("@", 1)
    prefix = local[0] if local else "*"
    return f"{prefix}***@{domain}"


def mask_phone(phone: str | None) -> str | None:
    """Mask middle digits of a phone number for safe logging."""
    if not phone:
        return phone
    digits = re.sub(r"\D", "", phone)
    if len(digits) <= 4:
        return "****"
    return f"{digits[:2]}{'*' * (len(digits) - 6)}{digits[-4:]}"


def mask_text_pii(text: str | None) -> str:
    """Redact emails and phone numbers in free-text log strings."""
    if not text:
        return ""
    masked = EMAIL_REGEX.sub(lambda m: mask_email(m.group(0)) or "[email]", text)
    masked = PHONE_REGEX.sub(lambda m: mask_phone(m.group(0)) or "[phone]", masked)
    return masked


def validate_outgoing_message(message_body: str, booking_confirmed: bool = False) -> tuple[bool, list[str]]:
    """Verify outgoing follow-up obeys no-fabrication guardrails before simulated delivery."""
    violations: list[str] = []
    lowered = message_body.lower()

    if re.search(r"(\$\s?\d+|₹\s?\d+|\d+%\s*(off|discount))", lowered):
        violations.append("fabricated_pricing_or_discount")
    if re.search(r"\b(guaranteed|100%\s+guarantee|promise\s+delivery\s+in)\b", lowered):
        violations.append("fabricated_guarantee")
    if not booking_confirmed and re.search(r"\b(your\s+meeting\s+is\s+(now\s+)?(confirmed|booked))\b", lowered):
        violations.append("unconfirmed_booking_claim")

    return (len(violations) == 0, violations)
