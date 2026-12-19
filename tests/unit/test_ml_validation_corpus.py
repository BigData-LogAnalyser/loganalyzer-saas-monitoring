"""Vérifier les incidents et la traçabilité du corpus de validation."""
from copy import deepcopy
import hashlib
import importlib.util
import json
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest


ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def builder(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "generator"))
    path = ROOT / "generator/build_ml_validation.py"
    spec = importlib.util.spec_from_file_location("tested_validation_builder", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def event():
    return {
        "timestamp": "2026-11-01T10:00:00.000Z",
        "level": "INFO",
        "service": "task-service",
        "message": "Requête HTTP traitée",
        "event_type": "http",
        "endpoint": "/api/tasks",
        "http_method": "GET",
        "status_code": 200,
        "response_time_ms": 150,
    }


@pytest.mark.parametrize("value,remaining", [(0.1, 1), (0.9, 0)])
def test_drop_keeps_only_selected_events(builder, event, value, remaining):
    result = builder.apply_incident(
        event, {"kind": "volume_drop", "retained_fraction": 0.5},
        SimpleNamespace(random=lambda: value),
    )
    assert len(result) == remaining


def test_spike_returns_independent_copies(builder, event):
    result = builder.apply_incident(
        event, {"kind": "volume_spike", "factor": 3}, None,
    )
    assert result == [event, event, event]
    result[0]["message"] = "Autre message"
    assert result[1]["message"] == event["message"]


@pytest.mark.parametrize("value,status,level", [
    (0.1, 503, "ERROR"), (0.9, 200, "INFO"),
])
def test_http_error_probability_controls_status(builder, event, value, status, level):
    result = builder.apply_incident(
        event, {"kind": "http_errors", "error_probability": 0.5},
        SimpleNamespace(random=lambda: value),
    )
    assert result[0]["status_code"] == status
    assert result[0]["level"] == level


@pytest.mark.parametrize("kind,family,field,original,addition", [
    ("http_latency", "http", "response_time_ms", 150, 2000),
    ("sql_latency", "sql", "sql_duration_ms", 60, 1000),
])
def test_latency_adds_duration_only_to_matching_family(
    builder, event, kind, family, field, original, addition,
):
    event.update(event_type=family)
    event[field] = original
    result = builder.apply_incident(
        event, {"kind": kind, "added_ms": addition}, None,
    )
    assert result[0][field] == original + addition

    other = {"event_type": "business", "message": "Action terminée"}
    before = deepcopy(other)
    assert builder.apply_incident(
        other, {"kind": kind, "added_ms": addition}, None,
    ) == [before]


def test_new_message_changes_application_events_only(builder):
    incident = {"kind": "new_message", "message": "Motif inhabituel"}
    application = {"event_type": "application", "message": "Ancien"}
    assert builder.apply_incident(application, incident, None)[0]["message"] == incident["message"]
    other = {"event_type": "sql", "message": "Ancien"}
    assert builder.apply_incident(other, incident, None)[0]["message"] == "Ancien"


def configure(monkeypatch, tmp_path, plan):
    source = tmp_path / "plan.json"
    source.write_text(json.dumps(plan), encoding="utf-8")
    output = tmp_path / "generated"
    monkeypatch.setattr(sys, "argv", [
        "build_ml_validation.py", "--workspace", str(tmp_path),
        "--plan", str(source), "--output", str(output),
    ])
    return source, output


def plan():
    return {
        "start_inclusive": "2026-11-01T00:00:00Z",
        "end_exclusive": "2026-11-02T00:00:00Z",
        "seed": 39,
        "incidents": [],
    }


def test_generated_corpus_has_exact_manifest_and_separate_truth(
    builder, monkeypatch, tmp_path,
):
    source, output = configure(monkeypatch, tmp_path, plan())
    builder.main()
    data_path = output / "validation.jsonl"
    rows = [json.loads(line) for line in data_path.read_text().splitlines()]
    manifest = json.loads((output / "validation-manifest.json").read_text())

    assert rows
    assert all(not builder.validate_event(row) for row in rows)
    assert manifest["events"] == len(rows)
    assert sum(manifest["families"].values()) == len(rows)
    assert sum(manifest["services"].values()) == len(rows)
    assert manifest["bytes"] == data_path.stat().st_size
    assert manifest["sha256"] == hashlib.sha256(data_path.read_bytes()).hexdigest()
    assert manifest["plan_sha256"] == hashlib.sha256(source.read_bytes()).hexdigest()
    assert json.loads((output / "validation-truth.json").read_text()) == plan()
    assert all("incidents" not in row and "known_type" not in row for row in rows)
    request_ids = [row["request_id"] for row in rows if row["event_type"] == "http"]
    assert len(request_ids) == len(set(request_ids))
    with pytest.raises(FileExistsError):
        builder.main()


@pytest.mark.parametrize("invalid", ["duration", "kind"])
def test_invalid_plan_is_rejected_before_creating_output(
    builder, monkeypatch, tmp_path, invalid,
):
    value = plan()
    if invalid == "duration":
        value["end_exclusive"] = value["start_inclusive"]
    else:
        value["incidents"] = [{
            "kind": "unknown", "start": value["start_inclusive"],
            "end": value["end_exclusive"], "service": "task-service",
        }]
    _, output = configure(monkeypatch, tmp_path, value)
    with pytest.raises(SystemExit):
        builder.main()
    assert not output.exists()


def test_overlapping_incidents_are_rejected(builder, event, monkeypatch, tmp_path):
    value = plan()
    incident = {
        "kind": "volume_spike", "factor": 2, "service": "task-service",
        "start": value["start_inclusive"], "end": value["end_exclusive"],
    }
    value["incidents"] = [incident, deepcopy(incident)]
    configure(monkeypatch, tmp_path, value)
    monkeypatch.setattr(builder, "normal_events", lambda *args: iter([event]))
    with pytest.raises(ValueError, match="superposés"):
        builder.main()


@pytest.mark.parametrize("value", [-1, 0, 21, 1000000, True, 2.5, "3", None])
def test_unbounded_spike_is_rejected(builder, event, value):
    with pytest.raises(ValueError, match="facteur"):
        builder.apply_incident(
            event, {"kind": "volume_spike", "factor": value}, None,
        )


def test_paths_must_remain_inside_workspace(builder, tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    assert builder.confined_path("data/output", root) == root / "data/output"
    with pytest.raises(ValueError):
        builder.confined_path("../outside", root)
    with pytest.raises(ValueError):
        builder.confined_path(tmp_path / "outside", root)
    with pytest.raises(ValueError):
        builder.confined_path(root, root)


def test_symlink_cannot_escape_workspace(builder, tmp_path):
    root = tmp_path / "workspace"
    outside = tmp_path / "outside"
    root.mkdir()
    outside.mkdir()
    (root / "link").symlink_to(outside, target_is_directory=True)
    with pytest.raises(ValueError):
        builder.confined_path("link/output", root)
