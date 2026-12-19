"""Vérifier le raccordement de la surveillance aux règles et à l’envoi."""
import importlib
import json
import sys
from types import SimpleNamespace
from unittest.mock import Mock
from datetime import datetime, timezone

import pytest

from checks import setup_ml


@pytest.fixture
def watcher(monkeypatch, tmp_path):
    monkeypatch.setitem(sys.modules, "setup_ml", setup_ml)
    module = importlib.import_module("checks.watch_ml_latency_alerts")
    policy_dir = tmp_path / "elasticsearch/ml"
    policy_dir.mkdir(parents=True)
    (policy_dir / "latency-alert-policy.json").write_text(json.dumps({
        "score_threshold": 25,
        "require_above_model_upper_bound": True,
        "mean_duration_must_exceed_ms": {
            "http-latency": 500, "sql-latency": 1000,
        },
    }))
    monkeypatch.setattr(module, "ROOT", tmp_path)
    monkeypatch.setattr(module, "STATE", tmp_path / "notifications")
    return module


def configure(monkeypatch, module, *, age_minutes=6, delivery="delivered"):
    record = {
        "job_id": module.JOBS[0],
        "timestamp": int(datetime.now(timezone.utc).timestamp() * 1000)
        - age_minutes * 60000,
        "bucket_span": 300,
        "is_interim": False,
        "function": "high_mean",
        "field_name": "event.duration",
        "partition_field_name": "service.name",
        "partition_field_value": "task-service",
        "detector_index": 0,
        "record_score": 80,
        "actual": [2000000000],
        "anomaly_score_explanation": {"upper_confidence_bound": 200000000},
    }

    def call(endpoint, payload=None, method="GET"):
        if endpoint == "/":
            return {"cluster_name": "loganalyzer-ml"}
        if module.JOBS[0] in endpoint:
            return {"count": 1, "records": [record]}
        return {"count": 0, "records": []}

    sender = Mock(return_value={"status": delivery})
    monkeypatch.setattr(module, "call", call)
    monkeypatch.setattr(module, "send_local_warning", sender)
    return sender


def arguments(apply):
    return SimpleNamespace(
        apply=apply, endpoint="http://127.0.0.1:12345/alerts", cooldown=900
    )


def report(module):
    return json.loads(
        (module.STATE / "latency-watch-latest.json").read_text()
    )["counts"]


def test_preview_never_sends(watcher, monkeypatch):
    sender = configure(monkeypatch, watcher)
    watcher.run_once(arguments(False))
    sender.assert_not_called()
    assert report(watcher)["preview_only"] == 1


def test_recent_alert_uses_persistent_journal_and_cooldown(watcher, monkeypatch):
    sender = configure(monkeypatch, watcher)
    watcher.run_once(arguments(True))
    sender.assert_called_once()
    options = sender.call_args.kwargs
    assert options["cooldown_seconds"] == 900
    assert options["incident_key"] == watcher.JOBS[0] + ":task-service"
    assert sender.call_args.args[2] == watcher.STATE / "latency.sqlite"
    assert report(watcher)["delivered"] == 1


def test_old_alert_is_not_sent(watcher, monkeypatch):
    sender = configure(monkeypatch, watcher, age_minutes=120)
    watcher.run_once(arguments(True))
    sender.assert_not_called()
    assert report(watcher)["blocked"] == 1


def test_cooldown_is_not_reported_as_delivery(watcher, monkeypatch):
    configure(monkeypatch, watcher, delivery="cooldown")
    watcher.run_once(arguments(True))
    counts = report(watcher)
    assert counts["cooldown"] == 1
    assert counts.get("delivered", 0) == 0
