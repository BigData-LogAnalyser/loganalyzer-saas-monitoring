"""Vérifier les décisions d’envoi avec un transport HTTP simulé."""
import json

import pytest
from unittest.mock import Mock
from ml import forecast_notification

from ml.forecast_notification import send_local_warning


@pytest.fixture
def receiver(monkeypatch):
    received = []
    connection = Mock()
    connection.getresponse.return_value.status = 204

    def request(method, target, body, headers):
        assert method == "POST"
        assert target == "/alerts"
        assert headers["Content-Type"] == "application/json"
        received.append(json.loads(body))

    connection.request.side_effect = request
    monkeypatch.setattr(
        forecast_notification, "HTTPConnection",
        lambda *args, **kwargs: connection,
    )
    return "http://127.0.0.1:12345/alerts", received


def test_notification_payload_is_sent(receiver, tmp_path):
    endpoint, received = receiver
    alert = {"id": "test-1", "status": "warning", "test": True}
    result = send_local_warning(alert, endpoint, tmp_path / "journal.sqlite")
    assert result["status"] == "delivered"
    assert received == [alert]


def test_same_alert_is_not_sent_twice(receiver, tmp_path):
    endpoint, received = receiver
    journal = tmp_path / "journal.sqlite"
    alert = {"id": "test-1", "status": "warning", "test": True}
    assert send_local_warning(alert, endpoint, journal)["status"] == "delivered"
    assert send_local_warning(alert, endpoint, journal)["status"] == "already_recorded"
    assert len(received) == 1


def test_new_alert_is_sent(receiver, tmp_path):
    endpoint, received = receiver
    for identifier in ("test-1", "test-2"):
        result = send_local_warning(
            {"id": identifier, "status": "warning", "test": True},
            endpoint, tmp_path / "journal.sqlite",
        )
        assert result["status"] == "delivered"
    assert len(received) == 2


@pytest.mark.parametrize("status", ["blocked", "normal"])
def test_inactive_alert_is_not_sent(receiver, tmp_path, status):
    endpoint, received = receiver
    result = send_local_warning(
        {"id": "test", "status": status}, endpoint, tmp_path / "journal.sqlite"
    )
    assert result["status"] == "not_sent"
    assert received == []


def test_external_destination_is_refused(tmp_path):
    with pytest.raises(ValueError, match="local"):
        send_local_warning(
            {"id": "test", "status": "warning"},
            "https://example.com/alerts", tmp_path / "journal.sqlite",
        )
