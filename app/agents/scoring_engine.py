"""Deterministic 100-point lead scoring engine with independent evidence-based confidence."""

from app.config import get_settings
from app.models.schemas import LeadCategory, QualificationExtraction, ScoringResult
from app.security.guardrails import GuardrailAssessment

SERVICE_POINTS = {"clear": 25, "partial": 12, "none": 0}
BUDGET_POINTS = {"high": 25, "medium": 15, "low": 5, "unknown": 0}
URGENCY_POINTS = {"immediate": 20, "short_term": 12, "exploratory": 4, "unknown": 0}
AUTHORITY_POINTS = {
    "decision_maker": 15,
    "influencer": 7,
    "non_decision_maker": 0,
    "unknown": 0,
}
INTENT_POINTS = {"strong": 15, "moderate": 8, "low": 2, "unknown": 0}


def compute_confidence(
    extraction: QualificationExtraction,
    raw_message: str,
    guardrails: GuardrailAssessment,
    qualification_mode: str = "gemini",
) -> float:
    """
    Compute confidence (0.0 - 1.0) from evidence completeness and clarity.
    Deliberately independent from lead score: an explicitly Cold lead can have high confidence,
    while an incomplete/ambiguous message gets low confidence and triggers human review.
    """
    evidence = 0.0
    if extraction.service_clarity != "none":
        evidence += 0.22 if extraction.service_clarity == "clear" else 0.14
    if extraction.budget_suitability != "unknown":
        evidence += 0.20
    if extraction.timeline_urgency != "unknown":
        evidence += 0.18
    if extraction.decision_authority_level != "unknown" or extraction.decision_maker is not None:
        evidence += 0.16
    if extraction.buying_intent != "unknown":
        evidence += 0.16

    word_count = len((raw_message or "").split())
    if word_count >= 10:
        evidence += 0.08
    elif word_count >= 5:
        evidence += 0.04

    if guardrails.prompt_injection_detected or extraction.prompt_injection_detected:
        evidence -= 0.25

    if len(extraction.missing_information) >= 3 and evidence > 0.58:
        evidence = min(evidence, 0.58)

    if qualification_mode == "deterministic_fallback" and word_count < 6:
        evidence -= 0.05

    return round(max(0.05, min(0.99, evidence)), 2)


def score_lead(
    extraction: QualificationExtraction,
    raw_message: str,
    guardrails: GuardrailAssessment,
    qualification_mode: str = "gemini",
) -> ScoringResult:
    """Apply deterministic Python scoring rubric and human-review overrides."""
    settings = get_settings()

    service_pts = SERVICE_POINTS[extraction.service_clarity]
    budget_pts = BUDGET_POINTS[extraction.budget_suitability]
    urgency_pts = URGENCY_POINTS[extraction.timeline_urgency]

    authority_key = extraction.decision_authority_level
    if authority_key == "unknown" and extraction.decision_maker is True:
        authority_key = "decision_maker"
    elif authority_key == "unknown" and extraction.decision_maker is False:
        authority_key = "non_decision_maker"
    authority_pts = AUTHORITY_POINTS[authority_key]

    intent_pts = INTENT_POINTS[extraction.buying_intent]

    total_score = service_pts + budget_pts + urgency_pts + authority_pts + intent_pts
    total_score = max(0, min(100, total_score))

    if total_score >= settings.hot_score_threshold:
        category = LeadCategory.HOT
    elif total_score >= settings.warm_score_threshold:
        category = LeadCategory.WARM
    else:
        category = LeadCategory.COLD

    signals: list[str] = []
    reason_parts: list[str] = []

    if extraction.service_clarity == "clear":
        signals.append("clear_service_requirement")
        reason_parts.append(f"clear service requirement ({extraction.service_required or 'specified'})")
    elif extraction.service_clarity == "partial":
        signals.append("partial_service_requirement")
        reason_parts.append("broad/partial service scope")
    else:
        reason_parts.append("unclear service requirement")

    if extraction.budget_suitability == "high":
        signals.append("budget_available")
        reason_parts.append("suitable budget")
    elif extraction.budget_suitability == "medium":
        signals.append("moderate_budget")
        reason_parts.append("moderate budget mentioned")
    elif extraction.budget_suitability == "low":
        signals.append("constrained_budget")
        reason_parts.append("low/constrained budget")
    else:
        reason_parts.append("missing budget")

    if extraction.timeline_urgency == "immediate":
        signals.append("urgent_timeline")
        reason_parts.append("urgent timeline")
    elif extraction.timeline_urgency == "short_term":
        signals.append("short_term_timeline")
        reason_parts.append("short-term timeline")
    elif extraction.timeline_urgency == "exploratory":
        signals.append("exploratory_timeline")
        reason_parts.append("exploratory timeline")
    else:
        reason_parts.append("missing timeline")

    if authority_key == "decision_maker":
        signals.append("decision_maker")
        reason_parts.append("confirmed decision-maker")
    elif authority_key == "influencer":
        signals.append("stakeholder_influencer")
        reason_parts.append("team stakeholder/influencer")
    elif authority_key == "non_decision_maker":
        signals.append("non_decision_maker")
        reason_parts.append("non-decision-maker")

    if extraction.buying_intent == "strong":
        signals.append("strong_buying_intent")
        reason_parts.append("strong buying intent")
    elif extraction.buying_intent == "moderate":
        signals.append("moderate_buying_intent")
        reason_parts.append("moderate buying intent")
    elif extraction.buying_intent == "low":
        signals.append("low_buying_intent")
        reason_parts.append("low/browsing intent")

    confidence = compute_confidence(
        extraction=extraction,
        raw_message=raw_message,
        guardrails=guardrails,
        qualification_mode=qualification_mode,
    )

    all_sensitivity = sorted(set(guardrails.sensitivity_flags + extraction.sensitivity_flags))
    if guardrails.prompt_injection_detected or extraction.prompt_injection_detected:
        if "prompt_injection" not in all_sensitivity:
            all_sensitivity.append("prompt_injection")

    human_review_reasons: list[str] = []
    if all_sensitivity:
        human_review_reasons.append(f"Sensitive/guardrail trigger: {', '.join(all_sensitivity)}")
    if confidence < settings.low_confidence_threshold:
        human_review_reasons.append(
            f"Low evidence confidence ({confidence:.2f} < {settings.low_confidence_threshold:.2f})"
        )

    requires_human_review = len(human_review_reasons) > 0
    reason_text = ", ".join(reason_parts).capitalize() + "."
    if requires_human_review:
        reason_text += f" Routed to human review ({'; '.join(human_review_reasons)})."

    return ScoringResult(
        score=total_score,
        category=category,
        reason=reason_text,
        confidence=confidence,
        signals=signals,
        signal_breakdown={
            "service_requirement": service_pts,
            "budget_suitability": budget_pts,
            "project_urgency": urgency_pts,
            "decision_authority": authority_pts,
            "buying_intent": intent_pts,
        },
        requires_human_review=requires_human_review,
        human_review_reasons=human_review_reasons,
    )
