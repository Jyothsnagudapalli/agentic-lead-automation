# LeadFlow AI – Agentic Lead Automation System

I developed LeadFlow AI as an end-to-end lead intake, qualification, scoring, and routing system for a technology-services business receiving enquiries from Instagram and its website.

The goal of the project was to build a reliable workflow where an LLM extracts structured lead information without having direct control over database writes, scoring rules, lead statuses, or customer messages. All business state transitions, follow-up limits, and escalation rules stay deterministic in Python.

## What the System Does

- **Lead capture and normalization**: Accepts incoming payloads from Instagram (`POST /webhook/instagram`) and website enquiry forms (`POST /webhook/website`), extracts inline email addresses and E.164 phone numbers, and maps both channels to a shared schema.
- **Deduplication and webhook idempotency**: Merges repeat customers across channels using normalized email, phone number, or channel IDs (never by name alone) and skips replayed webhook events via `processed_webhooks`.
- **Structured AI qualification**: Uses the Gemini API (`google-genai`) with Pydantic validation, malformed-JSON repair, bounded retries, and a deterministic rule-based fallback when no API key is configured.
- **Clarifying questions**: Generates up to two short clarifying questions when budget, timeline, scope, or decision-maker details are missing.
- **Deterministic scoring and confidence**: Scores leads from `0` to `100` (`HOT`: 70–100, `WARM`: 40–69, `COLD`: 0–39) and computes a separate evidence-completeness confidence score (`0.05–0.99`) so missing information never earns points.
- **Automated routing and follow-ups**:
  - **HOT**: Starts consultation slot proposals (`PROPOSED`) and confirms Google Meet or Microsoft Teams links only after explicit confirmation.
  - **WARM**: Sends an approved follow-up template with clarifying questions.
  - **COLD**: Sends a single low-touch acknowledgement and parks the lead.
- **Human handover and error recovery**: Routes low-confidence leads (`< 0.60`), complaints, legal threats, abusive messages, human-agent requests, and prompt injections to a Human Review queue, and records failed deliveries in an Error Queue with bounded retries.
- **Operations dashboard**: Includes an 8-page light-theme Streamlit CRM (`Overview`, `All Leads`, `Lead Details`, `Lead Simulator`, `Human Review`, `Evaluation`, `Error Queue`, and `Settings`) backed directly by SQLite.

## Architecture and Workflow

I separated probabilistic extraction from deterministic orchestration across these layers:

1. **Privilege boundary**: [`qualify_lead`](app/agents/qualification_agent.py) only returns a validated [`QualificationExtraction`](app/models/schemas.py) object. It cannot write to SQLite, change lead status, override scoring weights, or send messages.
2. **Central workflow orchestrator**: [`process_normalized_lead`](app/workflows/lead_workflow.py) coordinates idempotency checks, deduplication, guardrail inspection, qualification, Python scoring, routing, follow-up delivery, and audit logging inside a single database transaction.
3. **Validated state transitions**: [`transition_lead_status`](app/workflows/routing.py) enforces allowed transitions across `NEW`, `QUALIFYING`, `SCORED`, `FOLLOW_UP_SENT`, `HANDED_OVER`, `CLOSED`, and `OPTED_OUT`.
4. **SQLite persistence**: [`app/database/tables.py`](app/database/tables.py) stores records across seven tables: `leads`, `lead_activities`, `followups`, `audit_logs`, `error_queue`, `human_review`, and `processed_webhooks`.

## Technology Stack

- **Backend**: Python 3.11+, FastAPI, Uvicorn, Pydantic, python-dotenv
- **Database**: SQLite, SQLAlchemy
- **AI Qualification**: Google GenAI SDK (`google-genai`) with deterministic fallback
- **Dashboard**: Streamlit, Altair, Pandas
- **Evaluation & Testing**: Pandas, scikit-learn, Pytest, HTTPX

## Gemini Integration vs. Deterministic Fallback

- **Live Gemini Mode**: Enabled when `GEMINI_API_KEY` (or `GOOGLE_API_KEY`) is set in `.env` or environment variables. It calls `gemini-2.5-flash` with `response_schema=QualificationExtraction`, timeout handling (`15s`), JSON repair, and bounded exponential-backoff retries.
- **Deterministic Fallback Mode**: Used automatically when no API key is configured or when Gemini calls fail after retries. Every lead record, audit log, evaluation report, and the Streamlit UI (`Engine: Deterministic Fallback`) labels fallback runs explicitly so fallback outputs are never presented as live LLM responses.

## Security Guardrails and Human Review

- **Prompt injection defense**: Customer messages are wrapped inside `<UNTRUSTED_CUSTOMER_MESSAGE>` delimiters in `PROMPT_V2` and checked deterministically by [`inspect_customer_message`](app/security/guardrails.py). Injection attempts, legal threats, complaints, abusive language, and explicit requests for a human are escalated to `HANDED_OVER`.
- **Opt-out and messaging limits**: Explicit opt-out requests (`STOP`, `unsubscribe`, `do not contact me`, `no follow-up`, `opted out`) set `opt_out = True`, transition the lead to `OPTED_OUT`, cancel any pending/failed follow-ups, and block future automated messages. Non-opted-out leads are capped at 2 automated follow-ups, and outgoing messages are checked against fabricated prices, discounts, guarantees, or unconfirmed booking claims.
- **PII masking and secret safety**: Emails, phone numbers, and secret keys are masked or redacted inside `audit_logs` (`model_name`, `prompt_version`, `qualification_mode`, masked input/output, scoring, and routing decisions are recorded). API keys are loaded from environment variables and never exposed by `/api/settings` or the dashboard.

## Simulated vs. Real Components

- **Real and persistent**: FastAPI endpoints, SQLite storage, cross-channel deduplication, webhook idempotency, deterministic scoring, guardrail enforcement, PII masking, and Gemini SDK integration (when a key is provided).
- **Simulated by design**: Outbound Instagram/Website message delivery (`followup_service.py`) and Google Meet / Microsoft Teams meeting links (`"simulated": True`) are simulated locally so the system does not send external messages or book real calendars during testing.

## Setup and Running Locally

```powershell
cd C:\Users\DELL\.gemini\antigravity\scratch\agentic-lead-automation

# 1. Install dependencies
pip install -r requirements.txt

# 2. Optional: configure Gemini API key (leave unset to run in deterministic fallback mode)
copy .env.example .env

# 3. Optional: seed sample CRM records into SQLite
python scripts/seed_demo_data.py

# 4. Start the FastAPI backend
uvicorn app.main:app --reload --port 8000

# 5. Start the Streamlit dashboard (in a second terminal)
streamlit run dashboard/streamlit_app.py
```

## API Documentation

Once the FastAPI server is running on port `8000`, interactive API documentation is available at:

- **Swagger UI**: `http://127.0.0.1:8000/docs`
- **ReDoc**: `http://127.0.0.1:8000/redoc`

Key endpoints include `POST /webhook/instagram`, `POST /webhook/website`, `GET /api/leads`, `GET /api/leads/{lead_id}`, `POST /api/leads/{lead_id}/book`, `GET /api/human-review`, `POST /api/human-review/{review_id}/action`, `GET /api/errors`, `POST /api/errors/{error_id}/retry`, `GET /api/audit-logs`, `GET /api/settings`, and `POST /api/settings/test-gemini`.

## Evaluation Results and Tests

I evaluated the complete workflow on a 32-case synthetic dataset (`evaluation/synthetic_leads.json`) covering clear Hot/Warm/Cold leads, ambiguous short messages, cross-channel duplicates, idempotent replays, adversarial prompt injections, sensitive complaints, Hinglish/noisy text, and an opt-out case (`EVAL-31`). Ground-truth labels are kept separate from the model inputs during inference.

> **Important note:** Because no `GEMINI_API_KEY` was configured in this environment, these evaluation numbers were measured in **deterministic fallback mode**. Live Gemini API accuracy, latency, and token cost have not been evaluated yet.

- **Synthetic test cases evaluated**: `32` (`31` scored classification cases + `1` opt-out case `EVAL-31`; `30` unique leads excluding idempotent replay `EVAL-22`)
- **Prompt V2 accuracy**: `96.77%` (`30/31`)
- **Unique lead accuracy**: `96.67%` (`29/30`)
- **Hot Recall**: `100%`
- **Routing accuracy**: `100%` (`32/32`)
- **Automated tests (`pytest -v`)**: `21 passed, 0 failed`

### Prompt V1 vs. Prompt V2 Comparison

| Metric | V1 | V2 |
|---|---:|---:|
| Accuracy | 70.97% | 96.77% |
| Hot Recall | 72.73% | 100% |
| Routing | 59.38% | 100% |
| Unique Accuracy | — | 96.67% |

### Running Tests and Evaluation

```powershell
# Run the automated test suite
pytest -v

# Re-run the 32-case evaluation harness and regenerate reports
python evaluation/run_evaluation.py

# Syntax check main entrypoints
python -m py_compile app/main.py dashboard/streamlit_app.py
```

## Documentation

- [Workflow & State Transition Diagram](docs/workflow_diagram.md)
- [Prompt Pack & Follow-Up Templates](docs/prompt_pack.md)
- [Deterministic Scoring Rubric & Confidence Model](docs/scoring_rubric.md)
- [Mini Product Requirements Document (PRD)](docs/PRD.md)
- [Engineering Reflection](docs/reflection.md)
- [Evaluation Report (32 Synthetic Cases)](evaluation/reports/evaluation_report.md)

## Demo Video

Demo video link: To be added.

## Known Limitations and Future Improvements

- **Live Gemini API benchmarking**: The Gemini client path was verified with mocked responses and timeout tests, while live API evaluation requires supplying a valid `GEMINI_API_KEY` in `.env`.
- **External integrations**: Meta/Instagram webhook signature verification, live SMTP/DM transport, and real Google Calendar / Microsoft Teams booking APIs are not connected in this local build.
- **Multi-turn follow-ups**: The current pipeline focuses on initial enquiry qualification and routing rather than stateful multi-turn clarification conversations.
- **Future improvements**: Run live `v1` vs `v2` Gemini benchmarks, calibrate scoring thresholds using human-review overrides, and connect real channel adapters behind the existing service interfaces.
