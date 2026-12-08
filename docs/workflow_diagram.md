# LeadFlow AI — Workflow & State Transition Diagram

This diagram reflects the deterministic orchestration implemented in [`app/workflows/lead_workflow.py`](../app/workflows/lead_workflow.py), [`app/workflows/routing.py`](../app/workflows/routing.py), [`app/agents/qualification_agent.py`](../app/agents/qualification_agent.py), [`app/services/followup_service.py`](../app/services/followup_service.py), and [`app/services/error_service.py`](../app/services/error_service.py).

## End-to-End Processing Flow

```mermaid
flowchart TD
    IN["Instagram DM / Website Form"] --> CAP["Webhook Capture<br/>POST /webhook/instagram | /webhook/website"]
    CAP --> IDEM{"Webhook Event ID<br/>Already Processed?"}
    IDEM -- "Yes" --> REPLAY["Return Existing Lead<br/>idempotent_replay=true"]
    IDEM -- "No" --> NORM["Normalization<br/>Email, E.164 Phone, Inline Contacts"]

    NORM --> DEDUP["Deduplication<br/>Email / Phone / Channel External ID"]
    DEDUP --> STORE["CRM Storage (SQLite)<br/>Create or Merge Lead + Activity Log"]
    STORE --> GUARD["Guardrail Inspection<br/>Opt-Out, Injection, Legal, Abuse, Human Request"]

    GUARD -- "Opt-Out Detected" --> OPTOUT["Status: OPTED_OUT<br/>Stop Automated Messaging"]
    GUARD -- "Continue" --> QUAL["AI Qualification Agent<br/>Gemini API (or Deterministic Fallback)"]

    QUAL --> VAL{"Pydantic Validation<br/>QualificationExtraction"}
    VAL -- "Malformed JSON / Error" --> RETRY["JSON Repair + Bounded Retry<br/>Exponential Backoff"]
    RETRY -- "Recovered" --> SCORE
    RETRY -- "Retries Exhausted" --> FALLBACK["Safe Deterministic Fallback<br/>+ Queue LLM_QUALIFICATION_FALLBACK"]
    FALLBACK --> SCORE

    VAL -- "Valid" --> SCORE["CRM Qualification Update +<br/>Deterministic Lead Scoring (0-100 + Confidence)"]
    SCORE --> ROUTE{"Deterministic Routing<br/>Score, Confidence, Sensitivity"}

    ROUTE -- "Complaints / Legal Threats /<br/>Abuse / Injection / Human Request" --> HANDOVER["Status: HANDED_OVER<br/>Human Review Queue"]
    ROUTE -- "Low Confidence (< 0.60)" --> HANDOVER
    ROUTE -- "HOT (70-100)" --> HOT["HOT: Consultation Booking<br/>Propose Meet/Teams Slots (PROPOSED)"]
    ROUTE -- "WARM (40-69)" --> WARM["WARM: Personalised Follow-Up<br/>Template + 1-2 Clarifying Questions"]
    ROUTE -- "COLD (0-39)" --> COLD["COLD: Low-Touch Nurture / Park<br/>Single Acknowledgement"]

    HOT --> SEND["Simulated Delivery<br/>Max 2 Automated Follow-Ups"]
    WARM --> SEND
    COLD --> SEND

    SEND -- "Delivery Failed" --> ERRQ["Error Queue (error_queue)<br/>Bounded Retry / Manual Retry"]
    STORE -. "Unhandled DB / Webhook Exception" .-> ERRQ
```

## Validated Status Transitions

Enforced centrally by [`transition_lead_status`](../app/workflows/routing.py) (`LLM` cannot alter lead status directly):

```mermaid
stateDiagram-v2
    [*] --> NEW
    NEW --> QUALIFYING
    NEW --> HANDED_OVER
    NEW --> OPTED_OUT
    QUALIFYING --> SCORED
    QUALIFYING --> HANDED_OVER
    QUALIFYING --> OPTED_OUT
    QUALIFYING --> CLOSED
    SCORED --> FOLLOW_UP_SENT
    SCORED --> HANDED_OVER
    SCORED --> CLOSED
    SCORED --> OPTED_OUT
    FOLLOW_UP_SENT --> QUALIFYING
    FOLLOW_UP_SENT --> SCORED
    FOLLOW_UP_SENT --> HANDED_OVER
    FOLLOW_UP_SENT --> CLOSED
    FOLLOW_UP_SENT --> OPTED_OUT
    HANDED_OVER --> SCORED
    HANDED_OVER --> FOLLOW_UP_SENT
    HANDED_OVER --> CLOSED
    HANDED_OVER --> OPTED_OUT
    CLOSED --> QUALIFYING
    CLOSED --> OPTED_OUT
    OPTED_OUT --> [*]
```
