"""Fixtures communes : événements identifiés et aucun accès réseau en test unitaire."""
import socket

import pytest


@pytest.fixture(autouse=True)
def block_network_in_unit_tests(request, monkeypatch):
    if request.node.get_closest_marker("integration") or request.node.get_closest_marker("e2e"):
        return

    def forbidden(*args, **kwargs):
        raise AssertionError("Accès réseau interdit dans un test unitaire")

    monkeypatch.setattr(socket, "create_connection", forbidden)
    monkeypatch.setattr(socket.socket, "connect", forbidden)
    monkeypatch.setattr(socket.socket, "connect_ex", forbidden)


@pytest.fixture
def http_event():
    return {
        "timestamp": "2026-11-04T10:00:00.000Z",
        "level": "INFO",
        "service": "task-service",
        "message": "Liste des tâches consultée",
        "event_type": "http",
        "endpoint": "/api/tasks",
        "http_method": "GET",
        "status_code": 200,
        "response_time_ms": 125,
        "user_id": "U1",
        "organization_id": "ORG1",
    }
