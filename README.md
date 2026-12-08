# LeadFlow AI — Agentic Lead Automation System

LeadFlow AI captures incoming technology-services enquiries from **Instagram** and **Website** webhooks, normalizes them into a unified CRM schema, qualifies them via **Gemini API** (with structured Pydantic validation, malformed-JSON repair, bounded retries, and an explicitly tagged deterministic fallback), scores them deterministically in Python, enforces strict status transitions and security guardrails, automates template-constrained follow-ups, routes low-confidence or sensitive leads to a **Human Review Queue**, and benchmarks performance on 32 labelled synthetic cases.

## Documentation

- [Workflow & State Transition Diagram](docs/workflow_diagram.md)
- [Prompt Pack & Follow-Up Templates](docs/prompt_pack.md)
- [Deterministic Scoring Rubric & Confidence Model](docs/scoring_rubric.md)
- [Mini Product Requirements Document (PRD)](docs/PRD.md)
- [Engineering Reflection](docs/reflection.md)
- [Evaluation Report (32 Synthetic Cases)](evaluation/reports/evaluation_report.md)

## Architecture Highlights

- **LLM Privilege Boundary**: [`qualify_lead`](app/agents/qualification_agent.py) returns strictly validated [`QualificationExtraction`](app/models/schemas.py) data. The LLM cannot write to SQLite, send messages, alter scoring rules, or transition lead statuses.
- **Deterministic Orchestration**: [`process_normalized_lead`](app/workflows/lead_workflow.py) coordinates webhook idempotency (`processed_webhooks`), cross-channel deduplication (normalized email, E.164 phone, channel external ID — never name alone), guardrail scanning, qualification, 100-point Python scoring, routing, follow-up delivery, and masked audit logging (`audit_logs`) with `model_name`, `prompt_version`, and `qualification_mode`.
- **Light-Theme Operations Dashboard**: [`dashboard/streamlit_app.py`](dashboard/streamlit_app.py) provides 8 live SQLite-backed pages: Overview, All Leads, Lead Details, Lead Simulator, Human Review, Evaluation, Error Queue, and Settings.

## Deterministic Fallback vs. Live Gemini Mode

- **Live Gemini Mode**: Activated when `GEMINI_API_KEY` (or `GOOGLE_API_KEY`) is configured in `.env` or environment variables. Uses `google-genai` (`gemini-2.5-flash` by default) with `response_schema=QualificationExtraction`, timeout handling, JSON repair, and bounded exponential-backoff retries.
- **Deterministic Fallback Mode**: Automatically used when no API key is configured or when Gemini API calls fail after retries. Every lead record, audit log, evaluation report, and dashboard indicator (`Engine: Deterministic Fallback`) explicitly marks fallback execution and never disguises it as a real LLM response.

## Simulated vs. Real External Integrations

- **Real / Persistent**: FastAPI REST & webhook endpoints, SQLite + SQLAlchemy persistence across 7 tables, Pydantic schema validation, PII masking in audit logs, and Gemini SDK integration (when a valid key is supplied).
- **Simulated by Design**: Outbound Instagram/Website follow-up transport (`followup_service.py`) and Google Meet / Microsoft Teams consultation links (`"simulated": True`) are locally simulated to avoid sending unsolicited external messages during development and evaluation.

## Setup & Exact Run Commands

```powershell
cd C:\Users\DELL\.gemini\antigravity\scratch\agentic-lead-automation

# 1. Install dependencies
pip install -r requirements.txt

# 2. Optional: configure Gemini API key (omit to run in deterministic fallback mode)
copy .env.example .env

# 3. Optional: seed initial sample CRM records into SQLite
python scripts/seed_demo_data.py

# 4. Run FastAPI backend
uvicorn app.main:app --reload --port 8000

# 5. Run Streamlit CRM dashboard (in a second terminal)
streamlit run dashboard/streamlit_app.py
```

## Running Tests & Evaluation

```powershell
# Run full automated pytest suite
pytest -v

# Run 32-case evaluation comparing Prompt V1 vs Prompt V2
python evaluation/run_evaluation.py

# Compile-check core entrypoints
python -m py_compile app/main.py dashboard/streamlit_app.py
```

## Evaluation Methodology & Known Limitations

- [`evaluation/run_evaluation.py`](evaluation/run_evaluation.py) strips `group` and `ground_truth` labels before invoking [`process_normalized_lead`](app/workflows/lead_workflow.py) on an isolated in-memory SQLite database, ensuring zero label leakage.
- All 32 cases are accounted for explicitly: `31` scored Hot/Warm/Cold cases (`30` unique scored leads excluding idempotent replay `EVAL-22`) plus `1` non-classification opt-out compliance case (`EVAL-31`), with separate sub-audits for duplicate handling and sensitive-case routing.
- **Known Limitations**:
  - Live Gemini API requests, token cost, and network latency have not been measured in this environment because no `GEMINI_API_KEY` is configured.
  - Webhook signature verification for Meta/Instagram and live SMTP/Calendar APIs are not connected in this local version.
  - Current workflow handles single-turn initial qualification rather than multi-turn stateful clarification threads.
