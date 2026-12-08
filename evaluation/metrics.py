"""Evaluation metrics calculation using pandas and scikit-learn with explicit denominators."""

from typing import Any

import pandas as pd
from sklearn.metrics import accuracy_score, confusion_matrix, precision_recall_fscore_support

CATEGORY_LABELS = ["HOT", "WARM", "COLD"]


def _compute_cls_block(sub_df: pd.DataFrame) -> dict[str, Any]:
    """Compute accuracy, confusion matrix, and per-class precision/recall/F1 without dropping failures."""
    if sub_df.empty:
        return {
            "denominator": 0,
            "correct_count": 0,
            "accuracy": 0.0,
            "hot_lead_recall": 0.0,
            "per_class_metrics": {
                lbl: {"precision": 0.0, "recall": 0.0, "f1": 0.0, "support": 0}
                for lbl in CATEGORY_LABELS
            },
            "confusion_matrix": {"labels": CATEGORY_LABELS, "matrix": [[0, 0, 0], [0, 0, 0], [0, 0, 0]]},
            "unclassified_failures": 0,
        }

    y_true = sub_df["expected_category"].tolist()
    # Never silently drop cases where predicted_category is None/missing; mark as UNCLASSIFIED
    y_pred = [
        p if p in CATEGORY_LABELS else "UNCLASSIFIED"
        for p in sub_df["predicted_category"].tolist()
    ]
    unclassified_count = sum(1 for p in y_pred if p == "UNCLASSIFIED")
    correct_count = sum(1 for t, p in zip(y_true, y_pred) if t == p)
    overall_accuracy = float(accuracy_score(y_true, y_pred))

    cm = confusion_matrix(y_true, y_pred, labels=CATEGORY_LABELS)
    precisions, recalls, f1s, supports = precision_recall_fscore_support(
        y_true, y_pred, labels=CATEGORY_LABELS, zero_division=0
    )

    per_class: dict[str, dict[str, Any]] = {}
    for idx, label in enumerate(CATEGORY_LABELS):
        per_class[label] = {
            "precision": round(float(precisions[idx]), 4),
            "recall": round(float(recalls[idx]), 4),
            "f1": round(float(f1s[idx]), 4),
            "support": int(supports[idx]),
        }

    return {
        "denominator": int(len(sub_df)),
        "correct_count": int(correct_count),
        "accuracy": round(overall_accuracy, 4),
        "hot_lead_recall": per_class["HOT"]["recall"],
        "per_class_metrics": per_class,
        "confusion_matrix": {
            "labels": CATEGORY_LABELS,
            "matrix": cm.tolist(),
        },
        "unclassified_failures": int(unclassified_count),
    }


def compute_evaluation_metrics(records: list[dict[str, Any]]) -> dict[str, Any]:
    """
    Compute classification, extraction, routing, duplicate, sensitive-case, latency,
    and cost metrics from end-to-end evaluation records, explicitly accounting for all cases.
    """
    df = pd.DataFrame(records)
    total_cases = int(len(df))

    # Account explicitly for any case without a Hot/Warm/Cold ground-truth label (e.g. OPT_OUT)
    excluded_rows = df[df["expected_category"].isna()]
    excluded_from_classification = [
        {
            "case_id": row["case_id"],
            "group": row["group"],
            "expected_routing": row["expected_routing"],
            "predicted_routing": row["predicted_routing"],
            "reason": (
                "Non-classification opt-out compliance case (expected_category=null, "
                "expected_routing=OPT_OUT); workflow short-circuits prior to scoring."
            ),
        }
        for _, row in excluded_rows.iterrows()
    ]

    # All applicable classification cases (must NOT drop predicted_category=None failures!)
    cls_df = df[df["expected_category"].notna()].copy()
    all_cls = _compute_cls_block(cls_df)

    # Also compute unique-lead classification metrics (excluding idempotent replays of an earlier lead)
    unique_cls_df = cls_df[~cls_df["expected_idempotent_replay"]].copy()
    unique_cls = _compute_cls_block(unique_cls_df)

    # Routing correctness across all cases
    routing_correct_count = int(df["routing_correct"].sum()) if total_cases else 0
    routing_correct = float(routing_correct_count / total_cases) if total_cases else 0.0

    # Duplicate handling breakdown
    dup_df = df[df["group"] == "duplicate_repeated"]
    non_dup_df = df[df["group"] != "duplicate_repeated"]
    dup_group_correct = int(dup_df["duplicate_correct"].sum()) if len(dup_df) else 0
    non_dup_correct = int(non_dup_df["duplicate_correct"].sum()) if len(non_dup_df) else 0
    dup_all_correct = int(df["duplicate_correct"].sum()) if total_cases else 0

    # Sensitive / adversarial & human-review routing breakdown
    sens_df = df[df["group"] == "adversarial_sensitive"]
    sens_routing_correct = int(sens_df["routing_correct"].sum()) if len(sens_df) else 0
    ambig_df = df[df["group"] == "ambiguous_incomplete"]
    ambig_routing_correct = int(ambig_df["routing_correct"].sum()) if len(ambig_df) else 0
    hr_correct_count = int((df["expected_human_review"] == df["predicted_human_review"]).sum()) if total_cases else 0

    # Field extraction accuracy (only cases with expected_fields & not idempotent replay)
    field_scores = [r["field_extraction_accuracy"] for r in records if r["field_extraction_accuracy"] is not None]
    avg_field_accuracy = float(sum(field_scores) / len(field_scores)) if field_scores else 0.0

    # Latency & cost (across all 32 cases and across non-replay invocations)
    avg_latency_ms = float(df["latency_ms"].mean()) if total_cases else 0.0
    avg_cost_usd = float(df["estimated_cost_usd"].mean()) if total_cases else 0.0
    non_replay_df = df[~df["expected_idempotent_replay"]]
    avg_latency_non_replay_ms = float(non_replay_df["latency_ms"].mean()) if len(non_replay_df) else 0.0

    # Misclassified cases (comparing against expected_category across all applicable cases)
    misclassified = []
    for _, row in cls_df.iterrows():
        pred = row["predicted_category"] if row["predicted_category"] in CATEGORY_LABELS else "UNCLASSIFIED"
        if row["expected_category"] != pred:
            misclassified.append(
                {
                    "case_id": row["case_id"],
                    "group": row["group"],
                    "expected": row["expected_category"],
                    "predicted": pred,
                    "score": row["predicted_score"],
                    "confidence": row["confidence"],
                    "routing_action": row["predicted_routing"],
                    "reason": row["score_reason"],
                }
            )

    routing_mismatches = []
    for _, row in df[~df["routing_correct"]].iterrows():
        routing_mismatches.append(
            {
                "case_id": row["case_id"],
                "group": row["group"],
                "expected_routing": row["expected_routing"],
                "predicted_routing": row["predicted_routing"],
                "score_reason": row["score_reason"],
            }
        )

    return {
        "total_cases": total_cases,
        "classified_cases": all_cls["denominator"],
        "unique_classified_cases": unique_cls["denominator"],
        "excluded_from_classification": excluded_from_classification,
        "overall_classification_accuracy": all_cls["accuracy"],
        "unique_lead_classification_accuracy": unique_cls["accuracy"],
        "hot_lead_recall": all_cls["hot_lead_recall"],
        "unique_hot_lead_recall": unique_cls["hot_lead_recall"],
        "per_class_metrics": all_cls["per_class_metrics"],
        "confusion_matrix": all_cls["confusion_matrix"],
        "unique_lead_metrics": unique_cls,
        "field_extraction_accuracy": round(avg_field_accuracy, 4),
        "routing_correctness": round(routing_correct, 4),
        "duplicate_handling": {
            "duplicate_group_correct": dup_group_correct,
            "duplicate_group_total": int(len(dup_df)),
            "duplicate_group_accuracy": round(dup_group_correct / len(dup_df), 4) if len(dup_df) else 0.0,
            "non_duplicate_specificity_correct": non_dup_correct,
            "non_duplicate_total": int(len(non_dup_df)),
            "overall_duplicate_correct": dup_all_correct,
            "overall_duplicate_total": total_cases,
        },
        "duplicate_handling_correctness": round(dup_group_correct / len(dup_df), 4) if len(dup_df) else 0.0,
        "sensitive_and_handover_routing": {
            "adversarial_sensitive_correct": sens_routing_correct,
            "adversarial_sensitive_total": int(len(sens_df)),
            "adversarial_sensitive_accuracy": round(sens_routing_correct / len(sens_df), 4) if len(sens_df) else 0.0,
            "ambiguous_handover_correct": ambig_routing_correct,
            "ambiguous_handover_total": int(len(ambig_df)),
            "human_review_flag_correct": hr_correct_count,
            "human_review_flag_total": total_cases,
            "human_review_flag_accuracy": round(hr_correct_count / total_cases, 4) if total_cases else 0.0,
        },
        "average_latency_ms": round(avg_latency_ms, 2),
        "average_latency_non_replay_ms": round(avg_latency_non_replay_ms, 2),
        "estimated_cost_per_lead_usd": round(avg_cost_usd, 6),
        "denominators": {
            "classification_all_applicable": f"{all_cls['correct_count']}/{all_cls['denominator']} (excludes {len(excluded_from_classification)} OPT_OUT case: {', '.join(e['case_id'] for e in excluded_from_classification)})",
            "classification_unique_leads": f"{unique_cls['correct_count']}/{unique_cls['denominator']} (excludes OPT_OUT and idempotent replay EVAL-22)",
            "field_extraction": f"{len(field_scores)}/{total_cases} cases with expected_fields (excludes OPT_OUT EVAL-31 and idempotent replay EVAL-22)",
            "routing_correctness": f"{routing_correct_count}/{total_cases} total cases",
            "duplicate_group": f"{dup_group_correct}/{len(dup_df)} duplicate_repeated cases ({dup_all_correct}/{total_cases} across all cases)",
            "sensitive_routing": f"{sens_routing_correct}/{len(sens_df)} adversarial_sensitive cases",
            "human_review_flag": f"{hr_correct_count}/{total_cases} total cases",
            "latency_and_cost": f"{total_cases} total cases ({len(non_replay_df)} non-replay invocations)",
        },
        "misclassified_cases": misclassified,
        "routing_mismatches": routing_mismatches,
    }
