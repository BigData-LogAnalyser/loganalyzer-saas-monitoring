"""Vérifier les corpus synthétiques sans modifier les données du projet."""
from collections import Counter
from datetime import datetime, timedelta, timezone
import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

from generator import generate_ml
from ml.message_policy import decide_message


ROOT = Path(__file__).resolve().parents[2]


def read_rows(path):
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def test_normal_corpus_is_reproducible_ordered_and_valid():
    from app.validation import validate_event

    start = datetime(2026, 11, 1, tzinfo=timezone.utc)
    first = list(generate_ml.normal_events(start, 1, seed=39))
    second = list(generate_ml.normal_events(start, 1, seed=39))
    different = list(generate_ml.normal_events(start, 1, seed=40))

    assert first == second
    assert first != different
    assert first
    assert {row["service"] for row in first} == set(generate_ml.SERVICES)
    assert {row["event_type"] for row in first} == {
        "http", "sql", "application", "business",
    }
    assert [row["timestamp"] for row in first] == sorted(
        row["timestamp"] for row in first
    )
    for row in first:
        assert not validate_event(row), row
        moment = datetime.fromisoformat(row["timestamp"].replace("Z", "+00:00"))
        assert start <= moment < start + timedelta(days=1)


@pytest.mark.parametrize("start,days", [
    (datetime(2026, 11, 1), 1),
    (datetime(2026, 11, 1, tzinfo=timezone.utc), 0),
])
def test_invalid_generation_parameters_are_rejected(start, days):
    with pytest.raises(ValueError):
        list(generate_ml.normal_events(start, days))


@pytest.mark.parametrize("family", ["http", "sql", "business", "application"])
@pytest.mark.parametrize("service", generate_ml.SERVICES)
def test_each_event_family_respects_its_contract(family, service):
    from app.validation import validate_event

    class ControlledRandom:
        def choices(self, *args, **kwargs):
            return [family]

        def randint(self, first, last):
            return first

        def random(self):
            return 0

        def gauss(self, *args):
            return -100

    row = generate_ml.normal_event(
        7, datetime(2026, 11, 1, tzinfo=timezone.utc),
        service, ControlledRandom(),
    )
    assert not validate_event(row), row
    assert row["event_type"] == family
    if family == "http":
        assert row["status_code"] == 503
        assert row["level"] == "ERROR"
        assert row["response_time_ms"] == 10
        assert row["request_id"] == "ml-request-000000007"
    elif family == "sql":
        assert row["sql_duration_ms"] == 1
    elif family == "business":
        assert row["action"] and row["feature"]


def test_timestamp_converts_to_utc():
    moment = datetime(
        2026, 11, 1, 10, 30,
        tzinfo=timezone(timedelta(hours=1)),
    )
    assert generate_ml.timestamp(moment) == "2026-11-01T09:30:00.000Z"


def test_nlp_corpus_preserves_splits_labels_and_checksums(monkeypatch, tmp_path):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    path = ROOT / "generator/generate_nlp.py"
    spec = importlib.util.spec_from_file_location("tested_nlp_generator", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.main()

    folder = tmp_path / ".local/state/loganalyzer/ml/data/nlp-v1"
    manifest = json.loads((folder / "manifest.json").read_text())
    counts = {}
    novel_categories = {}

    for split in manifest["splits"]:
        name = split["split"]
        events_path = folder / split["events_file"]
        truth_path = folder / split["truth_file"]
        events = read_rows(events_path)
        truth = read_rows(truth_path)

        assert len(events) == len(truth) == split["events"]
        assert hashlib.sha256(events_path.read_bytes()).hexdigest() == split["events_sha256"]
        assert hashlib.sha256(truth_path.read_bytes()).hexdigest() == split["truth_sha256"]
        assert [row["source_line"] for row in truth] == list(range(1, len(truth) + 1))

        counts[name] = Counter(row["known_type"] for row in truth)
        novel_categories[name] = {
            row["category"] for row in truth if not row["known_type"]
        }
        for event, label in zip(events, truth):
            assert not module.validate_event(event)
            for values in label["expected_entities"].values():
                assert all(value in event["message"] for value in values)
            if name != "test" and label["known_type"]:
                assert label["wording_seen_in_training"]

    assert counts["train"] == {True: 360}
    assert counts["validation"] == {True: 120, False: 40}
    assert counts["test"] == {True: 180, False: 40}
    assert not novel_categories["train"]
    assert novel_categories["validation"].isdisjoint(novel_categories["test"])

    before = {item.name: item.read_bytes() for item in folder.iterdir()}
    with pytest.raises(FileExistsError):
        module.main()
    assert before == {item.name: item.read_bytes() for item in folder.iterdir()}


@pytest.mark.parametrize("message,proposed,novel,expected,source", [
    ("Connexion refusée", "auth_success", False, "auth_failure", "explicit_auth_rule"),
    ("Connexion autorisée", "auth_failure", False, "auth_success", "explicit_auth_rule"),
    ("Traitement terminé", "auth_success", False, "undetermined", "auth_abstention"),
    ("Rapport disponible", "report_ready", False, "report_ready", "classifier"),
    ("Connexion autorisée", "auth_success", True, "unknown", "novelty_filter"),
])
def test_message_policy_keeps_prediction_separate_from_decision(
    message, proposed, novel, expected, source,
):
    result = decide_message(message, proposed, potentially_novel=novel)
    assert result["model_category"] == proposed
    assert result["category"] == expected
    assert result["decision_source"] == source
