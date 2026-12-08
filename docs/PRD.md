# LeadFlow AI — Mini Product Requirements Document (PRD)

## 1. Product Overview

LeadFlow AI is an automated lead capture, qualification, scoring, and routing system built for a technology-services company receiving incoming enquiries through Instagram and its corporate website. It combines LLM-based structured information extraction (Gemini API with deterministic fallback) with Python-enforced business logic, SQLite CRM persistence, security guardrails, human-in-the-loop review, and an 8-page Streamlit operations dashboard.

## 2. Business Problem

Technology-services firms lose qualified pipeline when inbound enquiries from website forms and Instagram DMs arrive unstructured, contain incomplete project details (missing budget, timeline, or decision authority), span informal phrasing or regional languages (e.g., Hinglish), or sit unreviewed in disconnected inboxes. Conversely, giving an LLM unrestricted authority over CRM records or customer messaging creates unacceptable risks: fabricated pricing, unconfirmed meeting promises, prompt-injection manipulation, and mishandled complaints or legal escalations.

LeadFlow AI solves this by separating **probabilistic language extraction** (constrained to validated Pydantic schemas) from **deterministic state transitions, scoring, policy enforcement, and message delivery**.

## 3. Target Users

- **Sales Development Representatives / Account Executives**: Receive pre-qualified HOT leads with proposed consultation slots, structured requirement summaries, and clear scoring explanations.
- **Sales / Operations Managers**: Monitor pipeline distribution, inspect the Human Review Queue, override misclassifications with recorded reasons, and track audit trails.
- **AI / Platform Engineers**: Operate webhook reliability, monitor the Error Queue, compare prompt versions (`v1` vs `v2`), and verify guardrail compliance.

## 4. Functional Requirements

1. **Multi-Channel Capture & Normalization**: Ingest `POST /webhook/instagram` and `POST /webhook/website` into a unified `NormalizedLeadInput` and standard `LeadSchema`, extracting inline emails and E.164 phone numbers.
2. **Idempotency & Cross-Channel Deduplication**: Deduplicate repeated webhook event IDs (`processed_webhooks`) and merge returning leads across channels via normalized email, phone, or channel ID—never on name alone.
3. **Structured AI Qualification**: Extract service clarity, budget suitability, timeline urgency, decision-maker status, buying intent, missing fields, and up to 2 clarifying questions using Gemini API (`google-genai`) with JSON repair, retries, and an explicitly tagged deterministic fallback.
4. **Deterministic Scoring & Confidence**: Compute a 0–100 score (`HOT` 70–100, `WARM` 40–69, `COLD` 0–39) and an independent evidence-completeness confidence score (`0.05–0.99`).
5. **Policy-Driven Routing & Follow-Up**:
   - `HOT`: Propose consultation slots (`PROPOSED`) and confirm Google Meet/Teams only upon explicit booking confirmation.
   - `WARM`: Send template-constrained follow-up requesting 1–2 missing details.
   - `COLD`: Send a single low-touch acknowledgement and park.
   - Enforced caps: max 2 automated follow-ups per lead, strict opt-out blocking, no fabricated pricing/guarantees.
6. **Human Handover & Error Recovery**: Route low-confidence (`< 0.60`), sensitive, abusive, legal, complaint, human-requested, and prompt-injection cases to `human_review`; log delivery/API failures in `error_queue` with bounded retries.
7. **Auditability & Dashboard**: Persist masked `audit_logs` (including model name, prompt version, mode, scoring, and routing decisions) and expose an 8-page light-theme Streamlit CRM.

## 5. Automated vs. Human-Controlled Activities

| Activity | Automated System | Human Operator |
|---|---|---|
| Webhook ingestion, normalization, deduplication | Fully automated | Monitors exceptions |
| Field extraction & clarifying question drafting | Automated (Gemini / fallback) | Reviews on handover |
| Numerical score, status transitions, follow-up caps | Deterministic Python rules | Cannot be altered by LLM |
| Routine `HOT`/`WARM`/`COLD` template follow-ups | Automated (simulated delivery) | Can manually retry failures |
| Low-confidence, legal, complaint, or injection cases | Escalated automatically (`HANDED_OVER`) | Accepts, rejects, overrides category, assigns owner, closes |
| Consultation slot confirmation | Proposes slots only | Explicitly confirmed (`CONFIRMED`) |

## 6. User Workflow

1. Customer submits an enquiry via Website form or Instagram DM.
2. Backend normalizes contact fields, verifies webhook idempotency, and merges or creates the CRM lead in SQLite.
3. Guardrails inspect for opt-outs, injections, and sensitive triggers.
4. Qualification agent extracts structured JSON; scoring engine assigns score, category, reason, and confidence.
5. Routing engine either creates a `human_review` task or sends an approved template follow-up.
6. Sales operators manage leads, confirm bookings, resolve handovers, and retry failed tasks from the Streamlit dashboard.

## 7. Success Metrics

| Metric | Definition | Current Verified Status |
|---|---|---|
| **Speed to Lead** | Time from webhook ingestion to qualification & routing | Measured in offline fallback evaluation (`0.16 ms` avg processing time); live Gemini API latency not yet measured (no API key configured) |
| **Hot-Lead Recall** | Share of true `HOT` leads classified as `HOT` | `100.00%` (`11/11` applicable, `10/10` unique) in 32-case offline V2 evaluation (`deterministic_fallback`) |
| **Qualification Accuracy** | Hot/Warm/Cold classification & field extraction accuracy | `96.77%` (`30/31` applicable, `29/30` unique) and `94.17%` field extraction in V2 offline evaluation |
| **Human Handover Acceptance Rate** | Share of escalated handovers accepted by reviewers | Operational metric; not yet measured in live production |
| **Duplicate Prevention** | Accurate cross-channel merge & idempotent replay rate | `100.00%` (`3/3` duplicate/replay cases; `0/29` false merges) in offline evaluation & pytest |
| **Follow-Up Delivery Success** | Share of eligible follow-ups delivered cleanly | Simulated delivery (`100%` in default mode, retry recovery verified in pytest); live channel APIs not connected |

## 8. Risks & Mitigations

- **Prompt injection / adversarial inputs**: Mitigated via XML delimiter isolation, regex guardrail overlay, and mandatory escalation to Human Review.
- **Fabricated business commitments**: Mitigated by restricting automated messaging to approved Python templates checked by `validate_outgoing_message`.
- **Silent API / delivery failures**: Mitigated via bounded retries, exponential backoff, safe deterministic fallback, and persistent `error_queue`.
- **PII leakage in logs**: Mitigated via recursive email, phone, and secret redaction in `write_audit_log`.

## 9. Assumptions

- Initial deployment uses SQLite and simulated message/calendar transports before integrating live Meta Graph, SMTP, and Google Workspace/Teams APIs.
- Scoring weights and thresholds (`70` HOT, `40` WARM, `0.60` confidence) are configurable initial assumptions subject to calibration on historical conversion data.

## 10. Future Improvements

- Live Gemini API evaluation run across the 32-case benchmark once `GEMINI_API_KEY` is provisioned.
- Real Meta Instagram Webhook signature verification, SMTP/WhatsApp delivery adapters, and calendar free/busy API integration.
- Multi-turn conversational clarification state tracking when customers reply to `WARM` questions.
