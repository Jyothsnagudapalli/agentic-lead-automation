# LeadFlow AI — Engineering Reflection

## What Worked Well

Separating probabilistic extraction from deterministic business control proved to be the most effective architectural decision in LeadFlow AI. Restricting the qualification agent to returning a validated [`QualificationExtraction`](../app/models/schemas.py) Pydantic model prevented the LLM from directly mutating CRM rows, inventing prices, altering lead status, or bypassing follow-up caps. Similarly, decoupling **confidence** (evidence completeness) from **lead score** (commercial fit) solved a common failure mode: clearly unqualified student enquiries can be parked as `COLD` with high confidence, while terse urgent enquiries (`"Looking for automation urgently"`) are escalated to Human Review rather than dropped.

## Engineering Challenges

Handling messy real-world inputs—Hinglish phrasing (`"chahiye"`, `"jaldi"`, `"2.5L"`), typos (`"chabot"`, `"websit"`), and multi-channel duplicates—exposed brittle assumptions in the baseline `v1` extractor. During evaluation, ordering precedence mattered significantly: a college student writing *"I need a free AI chatbot project"* initially matched `"need a"` as moderate commercial intent (`WARM`) until non-commercial/student signals were prioritized ahead of generic intent phrases. Auditing the evaluation denominators also uncovered a subtle gap where opt-out compliance case `EVAL-31` and idempotent replay `EVAL-22` needed explicit accounting so metrics never silently drop failures or obscure denominators.

## Deterministic Fallback, LLM Latency & Cost Limitations

Because no `GEMINI_API_KEY` was provisioned in this environment, the Gemini API client (`google-genai`) could only be verified with mocked responses and timeout tests rather than live network calls. While the `v2` deterministic fallback provides reliable local execution and offline testing, rule-based extractors cannot generalize to arbitrary phrasing, subtle sarcasm, or complex multi-requirement scoping the way an LLM can. Conversely, live LLM calls introduce network latency (hundreds of milliseconds to seconds versus sub-millisecond fallback) and per-token API cost, requiring strict timeouts (`15s`), bounded retries, and JSON repair before falling back safely.

## Evaluation Limitations

The 32-case synthetic benchmark validates end-to-end orchestration, prompt-injection resistance, deduplication, and scoring logic, but it remains a small synthetic dataset evaluated in `deterministic_fallback` mode. Real production distributions will exhibit higher linguistic diversity, multi-turn replies, and shifting lead quality that require ongoing live Gemini benchmarking and reviewer feedback.

## Importance of Human-in-the-Loop & Future Improvements

Human-in-the-loop handover is essential not only for legal threats, complaints, and prompt injections, but also for preserving Hot-Lead Recall when high-urgency prospects send minimal context. With reviewer override actions (`ACCEPT`, `REJECT`, `OVERRIDE`, `ASSIGN`, `CLOSE`) logged in SQLite, future iterations can use human override records to recalibrate scoring thresholds, benchmark live Gemini `v1`/`v2` cost-accuracy trade-offs, and connect real Meta/SMTP/Calendar webhooks.
