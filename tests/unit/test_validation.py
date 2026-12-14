"""Contrat public des événements, domaines autorisés et diagnostics métier."""
import pytest

from app.validation import MAX_DURATION_MS, valid_timestamp, validate_event


@pytest.mark.parametrize("value", [
    "2026-11-04T10:00:00Z", "2026-11-04T10:00:00.123Z",
    "2026-11-04T11:00:00+01:00", "2026-11-04T10:00:00-14:00",
    "2026-11-04T10:00:00+14:00", "2024-02-29T10:00:00Z",
])
def test_valid_timestamp_accepts_explicit_timezone(value):
    assert valid_timestamp(value)


@pytest.mark.parametrize("value", [
    "2026-11-04", "2026-11-04T10:00:00", "2026-11-04 10:00:00Z",
    "2026-02-29T10:00:00Z", "2026-11-04T25:00:00Z",
    "2026-11-04T10:00:00+15:00", "2026-11-04T10:00:00+14:01",
    "2026-11-04T10:00:00+01:60", "2026-11-04T10:00:00.1234Z",
])
def test_invalid_timestamp_is_rejected(value):
    assert not valid_timestamp(value)


@pytest.mark.parametrize("family,fields", [
    ("http", {"endpoint": "/api/tasks", "http_method": "GET", "status_code": 200, "response_time_ms": 0}),
    ("application", {"action": "session_started"}),
    ("sql", {"db_query": "list_tasks", "sql_duration_ms": 1200}),
    ("business", {"action": "task-created", "feature": "tasks"}),
])
def test_four_families_share_the_common_contract(family, fields):
    event = dict(timestamp="2026-11-04T10:00:00Z", level="INFO", service="task-service",
                 message="Événement identifié", event_type=family, **fields)
    assert validate_event(event) == []


@pytest.mark.parametrize("level", ["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"])
def test_supported_levels(http_event, level):
    http_event["level"] = level
    assert validate_event(http_event) == []


@pytest.mark.parametrize("field,value,code", [
    ("timestamp", "2026-02-30T10:00:00Z", "INVALID_TIMESTAMP"),
    ("level", "WARN", "INVALID_LEVEL"),
    ("level", "info", "INVALID_LEVEL"),
    ("service", "Task Service", "INVALID_VALUE"),
    ("service", "x" * 65, "INVALID_VALUE"),
    ("message", "", "EMPTY_FIELD"),
    ("message", "  ", "EMPTY_FIELD"),
    ("message", "ligne\ninterdite", "INVALID_VALUE"),
    ("message", "x" * 4097, "INVALID_VALUE"),
    ("message", None, "INVALID_TYPE"),
    ("user_id", "x" * 257, "INVALID_VALUE"),
    ("endpoint", "api/tasks", "INVALID_VALUE"),
    ("endpoint", "/api/tasks?q=1", "INVALID_VALUE"),
    ("endpoint", "/api/tasks#id", "INVALID_VALUE"),
    ("endpoint", "/api/ tasks", "INVALID_VALUE"),
    ("endpoint", "/" + "x" * 2048, "INVALID_VALUE"),
    ("http_method", "G3T", "INVALID_VALUE"),
    ("status_code", True, "INVALID_TYPE"),
    ("status_code", "200", "INVALID_TYPE"),
    ("status_code", 99, "INVALID_VALUE"),
    ("status_code", 600, "INVALID_VALUE"),
    ("response_time_ms", -1, "INVALID_DURATION"),
    ("response_time_ms", MAX_DURATION_MS + 1, "INVALID_DURATION"),
    ("response_time_ms", 1.5, "INVALID_TYPE"),
    ("response_time_ms", False, "INVALID_TYPE"),
    ("event_type", "unknown", "INVALID_FAMILY"),
    ("unexpected", "x", "UNKNOWN_FIELD"),
    ("db_query", "SELECT", "FIELD_NOT_ALLOWED"),
])
def test_invalid_values_have_field_specific_diagnostics(http_event, field, value, code):
    http_event[field] = value
    errors = validate_event(http_event)
    assert any(e["field"] == field and e["code"] == code for e in errors)


@pytest.mark.parametrize("field", ["timestamp", "level", "service", "message", "event_type",
                                   "endpoint", "http_method", "status_code", "response_time_ms"])
def test_missing_common_or_family_field_is_identified(http_event, field):
    del http_event[field]
    assert any(e["field"] == field and e["code"] == "REQUIRED_FIELD" for e in validate_event(http_event))


@pytest.mark.parametrize("value", [None, [], "texte", 7])
def test_non_object_row_is_rejected(value):
    assert validate_event(value)[0]["code"] == "ROW_STRUCTURE"


def test_incompatible_business_pair():
    event = dict(timestamp="2026-11-04T10:00:00Z", level="INFO", service="task-service",
                 message="Action", event_type="business", action="task-created", feature="reports")
    assert any(e["field"] == "feature" and e["code"] == "INVALID_VALUE" for e in validate_event(event))
