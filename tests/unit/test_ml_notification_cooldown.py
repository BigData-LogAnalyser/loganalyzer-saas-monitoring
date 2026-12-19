"""Éviter plusieurs notifications rapprochées pour un même incident."""
from unittest.mock import Mock

import pytest

from ml import forecast_notification
from ml.forecast_notification import send_local_warning


@pytest.fixture
def sender(monkeypatch, tmp_path):
    connection = Mock()
    connection.getresponse.return_value.status = 204
    monkeypatch.setattr(
        forecast_notification, "HTTPConnection",
        lambda *args, **kwargs: connection,
    )

    def send(identifier, now, incident="http-latency:task-service"):
        return send_local_warning(
            {"id": identifier, "status": "warning"},
            "http://127.0.0.1:12345/alerts",
            tmp_path / "journal.sqlite",
            cooldown_seconds=900,
            incident_key=incident,
            now_seconds=now,
        )

    return send, connection


def test_same_incident_waits_fifteen_minutes(sender):
    send, connection = sender
    assert send("first", 1000)["status"] == "delivered"
    assert send("second", 1300)["status"] == "cooldown"
    assert connection.request.call_count == 1


def test_notification_is_possible_after_delay(sender):
    send, connection = sender
    assert send("first", 1000)["status"] == "delivered"
    assert send("second", 1900)["status"] == "delivered"
    assert connection.request.call_count == 2


def test_other_service_is_independent(sender):
    send, connection = sender
    assert send("first", 1000)["status"] == "delivered"
    assert send("second", 1001, "http-latency:report-service")["status"] == "delivered"
    assert connection.request.call_count == 2


def test_exact_duplicate_remains_blocked_after_delay(sender):
    send, connection = sender
    assert send("first", 1000)["status"] == "delivered"
    assert send("first", 3000)["status"] == "already_recorded"
    assert connection.request.call_count == 1
