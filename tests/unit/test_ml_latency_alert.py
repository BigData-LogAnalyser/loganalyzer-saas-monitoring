"""Vérifier les seuils et empêcher les alertes anciennes ou incomplètes."""
from copy import deepcopy

import pytest

from ml.latency_alert import evaluate_current_latency, evaluate_latency


@pytest.fixture
def example():
    record = {
        "job_id": "loganalyzer-http-latency-5m-v1",
        "is_interim": False,
        "function": "high_mean",
        "field_name": "event.duration",
        "timestamp": 1800000000000,
        "bucket_span": 300,
        "detector_index": 0,
        "partition_field_name": "service.name",
        "partition_field_value": "task-service",
        "record_score": 80,
        "actual": [2000000000],
        "anomaly_score_explanation": {"upper_confidence_bound": 200000000},
    }
    policy = {
        "score_threshold": 25,
        "require_above_model_upper_bound": True,
        "mean_duration_must_exceed_ms": {
            "http-latency": 500, "sql-latency": 1000,
        },
    }
    return record, policy


def test_recent_slow_request_is_eligible(example):
    record, policy = example
    result = evaluate_current_latency(record, policy, record["timestamp"] + 360000)
    assert result["status"] == "warning"
    assert result["observed_ms"] == 2000


def test_old_anomaly_is_blocked(example):
    record, policy = example
    result = evaluate_current_latency(record, policy, record["timestamp"] + 3600000)
    assert result["status"] == "blocked"


def test_unfinished_period_is_blocked(example):
    record, policy = example
    result = evaluate_current_latency(record, policy, record["timestamp"] + 1000)
    assert result["status"] == "blocked"


@pytest.mark.parametrize("change, expected", [
    ({"record_score": 24}, "normal"),
    ({"actual": [500000000]}, "normal"),
    ({"is_interim": True}, "blocked"),
    ({"anomaly_score_explanation": {}}, "blocked"),
    ({"actual": [float("nan")]}, "blocked"),
])
def test_conditions_are_checked_separately(example, change, expected):
    record, policy = example
    record = {**deepcopy(record), **change}
    assert evaluate_latency(record, policy)["status"] == expected


def test_no_alert_inside_usual_bound(example):
    record, policy = example
    record["anomaly_score_explanation"]["upper_confidence_bound"] = 3000000000
    assert evaluate_latency(record, policy)["status"] == "normal"


def test_input_record_is_preserved(example):
    record, policy = example
    original = deepcopy(record)
    evaluate_latency(record, policy)
    assert record == original
