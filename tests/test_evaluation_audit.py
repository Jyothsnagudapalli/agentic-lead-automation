"""Tests for evaluation metric accounting and never silently dropping failed classifications."""

from evaluation.metrics import compute_evaluation_metrics


def test_metrics_never_silently_drop_unclassified_failures():
    records = [
        {
            "case_id": "T1",
            "group": "clear_hot",
            "expected_category": "HOT",
            "predicted_category": "HOT",
            "predicted_score": 85,
            "confidence": 0.9,
            "score_reason": "ok",
            "expected_routing": "HOT_BOOKING",
            "predicted_routing": "HOT_BOOKING",
            "routing_correct": True,
            "expected_duplicate": False,
            "expected_idempotent_replay": False,
            "duplicate_correct": True,
            "expected_human_review": False,
            "predicted_human_review": False,
            "field_extraction_accuracy": 1.0,
            "latency_ms": 1.0,
            "estimated_cost_usd": 0.0,
        },
        {
            "case_id": "T2",
            "group": "clear_warm",
            "expected_category": "WARM",
            "predicted_category": None,  # Failure MUST NOT be excluded!
            "predicted_score": None,
            "confidence": None,
            "score_reason": "failed",
            "expected_routing": "WARM_NURTURE",
            "predicted_routing": "FAILED",
            "routing_correct": False,
            "expected_duplicate": False,
            "expected_idempotent_replay": False,
            "duplicate_correct": True,
            "expected_human_review": False,
            "predicted_human_review": False,
            "field_extraction_accuracy": 0.0,
            "latency_ms": 1.0,
            "estimated_cost_usd": 0.0,
        },
        {
            "case_id": "T3",
            "group": "adversarial_sensitive",
            "expected_category": None,  # Legitimate non-classification OPT_OUT
            "predicted_category": None,
            "predicted_score": None,
            "confidence": None,
            "score_reason": None,
            "expected_routing": "OPT_OUT",
            "predicted_routing": "OPT_OUT",
            "routing_correct": True,
            "expected_duplicate": False,
            "expected_idempotent_replay": False,
            "duplicate_correct": True,
            "expected_human_review": False,
            "predicted_human_review": False,
            "field_extraction_accuracy": None,
            "latency_ms": 0.5,
            "estimated_cost_usd": 0.0,
        },
    ]

    metrics = compute_evaluation_metrics(records)
    assert metrics["total_cases"] == 3
    assert metrics["classified_cases"] == 2  # T1 + T2 (T2 is NOT dropped!)
    assert metrics["overall_classification_accuracy"] == 0.5  # 1/2
    assert len(metrics["excluded_from_classification"]) == 1
    assert metrics["excluded_from_classification"][0]["case_id"] == "T3"
    assert len(metrics["misclassified_cases"]) == 1
    assert metrics["misclassified_cases"][0]["predicted"] == "UNCLASSIFIED"
