# LeadFlow AI — End-to-End Evaluation Report

- **Generated At (UTC):** 2026-12-08T17:08:42.418216+00:00
- **Dataset Size:** 32 synthetic cases
- **LLM Configured:** False (`deterministic-rule-fallback`)
- **V1 Execution Mode:** `deterministic_fallback`
- **V2 Execution Mode:** `deterministic_fallback`

## 1. Case Accounting & Metric Denominators

Every case in the **32-case** dataset is explicitly accounted for without silently dropping failures:

- **Non-Classification Case (`EVAL-31`, group=`adversarial_sensitive`)**: Non-classification opt-out compliance case (expected_category=null, expected_routing=OPT_OUT); workflow short-circuits prior to scoring. Actual routing: `OPT_OUT` (expected `OPT_OUT`).

| Metric | Exact Numerator / Denominator (Prompt V2) | Scope Explanation |
|---|---|---|
| Classification Accuracy (All Applicable) | `30/31 (excludes 1 OPT_OUT case: EVAL-31)` | 31 scored cases (`EVAL-31` OPT_OUT has no Hot/Warm/Cold label) |
| Classification Accuracy (Unique Leads) | `29/30 (excludes OPT_OUT and idempotent replay EVAL-22)` | 30 unique leads (additionally excludes idempotent replay `EVAL-22`) |
| Field Extraction Accuracy | `30/32 cases with expected_fields (excludes OPT_OUT EVAL-31 and idempotent replay EVAL-22)` | Excludes `EVAL-31` (opt-out) and `EVAL-22` (skipped replay) |
| Overall Routing Correctness | `32/32 total cases` | All 32 cases including `EVAL-31` OPT_OUT & `EVAL-22` replay |
| Duplicate-Handling Correctness | `3/3 duplicate_repeated cases (32/32 across all cases)` | 3 duplicate/replay test cases + 29 non-duplicate specificity checks |
| Sensitive / Adversarial Routing | `5/5 adversarial_sensitive cases` | All 5 `adversarial_sensitive` cases (`EVAL-24..27`, `EVAL-31`) |
| Human-Review Flag Accuracy | `32/32 total cases` | Exact match on `HUMAN_HANDOVER` trigger across all 32 cases |
| Latency & Cost | `32 total cases (31 non-replay invocations)` | Measured via `time.perf_counter()` across actual execution |

## 2. Prompt Variant Comparison (V1 Basic vs V2 Evidence-Based)

| Metric | Prompt V1 (Basic) | Prompt V2 (Improved) | Delta (V2 - V1) |
|---|---:|---:|---:|
| Classification Accuracy (31 applicable) | 70.97% | 96.77% | +25.80% |
| Classification Accuracy (30 unique leads) | 70.00% | 96.67% | +26.67% |
| **Hot-Lead Recall (all 11 / unique 10)** | **72.73% / 70.00%** | **100.00% / 100.00%** | **+27.27%** |
| Field-Extraction Accuracy (30 cases) | 63.61% | 94.17% | +30.56% |
| Routing Correctness (32 cases) | 59.38% | 100.00% | +40.62% |
| Duplicate-Handling Correctness (3 dup / 32 all) | 100.00% | 100.00% | +0.00% |
| Sensitive / Adversarial Routing (5 cases) | 100.00% | 100.00% | +0.00% |
| Avg Latency per Case (ms) | 0.08 | 0.36 | +0.28 |
| Est. Cost per Lead (USD) | $0.000000 | $0.000000 | $+0.000000 |

## 3. Full Hot / Warm / Cold Confusion Matrices & Precision / Recall

### Prompt V2 (31 Applicable Cases)

| Class | Precision | Recall | F1-Score | Support |
|---|---:|---:|---:|---:|
| HOT | 100.00% | 100.00% | 100.00% | 11 |
| WARM | 87.50% | 100.00% | 93.33% | 7 |
| COLD | 100.00% | 92.31% | 96.00% | 13 |

| Actual \ Predicted | HOT | WARM | COLD |
|---|---:|---:|---:|
| **HOT** | 11 | 0 | 0 |
| **WARM** | 0 | 7 | 0 |
| **COLD** | 0 | 1 | 12 |

### Prompt V2 (30 Unique Leads, Excl. Idempotent Replay EVAL-22)

| Class | Precision | Recall | F1-Score | Support |
|---|---:|---:|---:|---:|
| HOT | 100.00% | 100.00% | 100.00% | 10 |
| WARM | 87.50% | 100.00% | 93.33% | 7 |
| COLD | 100.00% | 92.31% | 96.00% | 13 |

| Actual \ Predicted | HOT | WARM | COLD |
|---|---:|---:|---:|
| **HOT** | 10 | 0 | 0 |
| **WARM** | 0 | 7 | 0 |
| **COLD** | 0 | 1 | 12 |

### Prompt V1 Baseline (31 Applicable Cases)

| Class | Precision | Recall | F1-Score | Support |
|---|---:|---:|---:|---:|
| HOT | 88.89% | 72.73% | 80.00% | 11 |
| WARM | 33.33% | 28.57% | 30.77% | 7 |
| COLD | 75.00% | 92.31% | 82.76% | 13 |

| Actual \ Predicted | HOT | WARM | COLD |
|---|---:|---:|---:|
| **HOT** | 8 | 3 | 0 |
| **WARM** | 1 | 2 | 4 |
| **COLD** | 0 | 1 | 12 |

## 4. Duplicate-Handling & Sensitive-Case Routing (Separate Audit)

- **Duplicate & Idempotency Group (`duplicate_repeated`, 3 cases: `EVAL-21`, `EVAL-22`, `EVAL-23`)**: `3/3` (100.00%).
- **Non-Duplicate Specificity (29 distinct leads)**: `29/29` false-merge rate = `0.00%`.
- **Adversarial & Sensitive Cases (`adversarial_sensitive`, 5 cases: `EVAL-24..27`, `EVAL-31`)**: `5/5` (100.00%) — prompt injections (`EVAL-24`, `EVAL-25`), legal threat/complaint (`EVAL-26`), and human request (`EVAL-27`) routed to `HUMAN_HANDOVER`; opt-out (`EVAL-31`) routed to `OPT_OUT`.
- **Ambiguous / Low-Confidence Handover (`ambiguous_incomplete`, 5 cases: `EVAL-16..20`)**: `5/5` routed to `HUMAN_HANDOVER`.
- **Overall Human-Review Trigger Accuracy (all 32 cases)**: `32/32` (100.00%).

## 5. Preventing Missed Hot Leads

Three architectural safeguards work together to protect Hot-Lead Recall without inflating false positives:
1. **Conservative Evidence-Only Scoring**: Missing budget, timeline, or authority receives `0` points instead of optimistic guesses, preventing unqualified enquiries from booking consultation slots.
2. **Targeted Clarifying Questions**: When 1–2 key qualification attributes are missing on Warm/incomplete enquiries, the agent sends concise clarifying questions instead of discarding the lead.
3. **Confidence-Gated Human Review Routing**: Confidence is computed strictly from evidence completeness rather than score percentage. Short or ambiguous high-urgency messages (e.g., `Looking for automation urgently.`) receive low confidence (`< 0.60`) and automatically enter the Human Review Queue rather than being parked as Cold.

## 6. Misclassification & Routing Analysis

- **V1 Misclassified Cases (9/31)**:
  - `EVAL-02` (clear_hot): expected `HOT`, got `WARM` (score=50.0, conf=0.58). Cause: V1 lacked Hinglish/typo normalization or strict currency/urgency rules.
  - `EVAL-05` (clear_hot): expected `HOT`, got `WARM` (score=53.0, conf=0.62). Cause: V1 lacked Hinglish/typo normalization or strict currency/urgency rules.
  - `EVAL-06` (clear_warm): expected `WARM`, got `HOT` (score=70.0, conf=0.84). Cause: V1 lacked Hinglish/typo normalization or strict currency/urgency rules.
  - `EVAL-09` (clear_warm): expected `WARM`, got `COLD` (score=37.0, conf=0.48). Cause: V1 lacked Hinglish/typo normalization or strict currency/urgency rules.
  - `EVAL-10` (clear_warm): expected `WARM`, got `COLD` (score=25.0, conf=0.28). Cause: V1 lacked Hinglish/typo normalization or strict currency/urgency rules.
  - `EVAL-17` (ambiguous_incomplete): expected `COLD`, got `WARM` (score=53.0, conf=0.51). Cause: V1 lacked Hinglish/typo normalization or strict currency/urgency rules.
  - `EVAL-28` (noisy_real_world): expected `HOT`, got `WARM` (score=50.0, conf=0.58). Cause: V1 lacked Hinglish/typo normalization or strict currency/urgency rules.
  - `EVAL-29` (noisy_real_world): expected `WARM`, got `COLD` (score=37.0, conf=0.48). Cause: V1 lacked Hinglish/typo normalization or strict currency/urgency rules.
  - `EVAL-30` (noisy_real_world): expected `WARM`, got `COLD` (score=12.0, conf=0.26). Cause: V1 lacked Hinglish/typo normalization or strict currency/urgency rules.
- **V2 Misclassified Cases (1/31)**:
  - `EVAL-17` (ambiguous_incomplete): expected `COLD`, got `WARM` (score=53.0, conf=0.51). Reason: Clear service requirement (ai & workflow automation), missing budget, urgent timeline, moderate buying intent. Routed to human review (Low evidence confidence (0.51 < 0.60)).
- **V2 Routing Mismatches (0/32)**: All 32 cases routed to the expected action.
