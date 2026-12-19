"""Vérifier le contrat HTTP des demandes NLP sans service externe."""
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from elasticsearch import ConflictError, NotFoundError
from flask import Flask

from app import log_actions


INDEX = "loganalyzer-logs-2099.01.02"
QUEUE = "loganalyzer-ml-nlp-requests-v1"
URL = "/api/v1/logs/example/analysis?index=" + INDEX


@pytest.fixture
def analysis_api(monkeypatch):
    monkeypatch.setenv("NLP_DEMO_REQUESTS_ENABLED", "1")
    backend = MagicMock()
    backend.__enter__.return_value = backend
    backend.info.return_value = {"cluster_name": "loganalyzer-ml"}
    backend.indices.get_mapping.return_value = {
        QUEUE: {"mappings": {"_meta": {"purpose": "scrum39-nlp-requests"}}}
    }

    def get_document(*, index, id):
        if index == QUEUE:
            raise NotFoundError(
                "absent", meta=SimpleNamespace(status=404), body={}
            )
        return {"_source": {"message": "Connexion autorisée"}}

    backend.get.side_effect = get_document
    monkeypatch.setattr(log_actions, "elasticsearch_client", lambda: backend)
    app = Flask(__name__)
    app.config["TESTING"] = True
    log_actions.register_log_actions(app)
    return app.test_client(), backend


def test_disabled_analysis_does_not_contact_backend(analysis_api, monkeypatch):
    client, backend = analysis_api
    monkeypatch.delenv("NLP_DEMO_REQUESTS_ENABLED")
    assert client.post(URL, json={}).status_code == 404
    backend.info.assert_not_called()


@pytest.mark.parametrize("query", [
    "",
    "?index=other",
    "?index=" + INDEX + "&index=" + INDEX,
    "?index=" + INDEX + "&extra=1",
])
def test_invalid_scope_is_rejected(analysis_api, query):
    client, backend = analysis_api
    response = client.post("/api/v1/logs/example/analysis" + query, json={})
    assert response.status_code == 400
    backend.info.assert_not_called()


def test_post_requires_json_and_empty_object(analysis_api):
    client, backend = analysis_api
    assert client.post(URL, data="test").status_code == 415
    assert client.post(URL, json={"force": True}).status_code == 400
    backend.index.assert_not_called()


def test_foreign_origin_is_rejected(analysis_api):
    client, backend = analysis_api
    response = client.post(
        URL, json={}, headers={"Origin": "https://example.invalid"}
    )
    assert response.status_code == 403
    backend.info.assert_not_called()


def test_get_absent_request_does_not_create_job(analysis_api):
    client, backend = analysis_api
    response = client.get(URL)
    assert response.status_code == 200
    assert response.json["status"] == "not_requested"
    assert response.headers["Cache-Control"] == "no-store"
    backend.index.assert_not_called()


def test_post_creates_job_for_exact_document(analysis_api):
    client, backend = analysis_api
    response = client.post(URL, json={})
    assert response.status_code == 202
    assert response.json["status"] == "queued"
    options = backend.index.call_args.kwargs
    assert options["index"] == QUEUE
    assert options["op_type"] == "create"
    assert options["document"]["target_index"] == INDEX
    assert options["document"]["log_id"] == "example"


@pytest.mark.parametrize("status", ["queued", "running"])
def test_repeated_request_keeps_existing_job(analysis_api, status):
    client, backend = analysis_api
    backend.get.side_effect = lambda **kwargs: {
        "_source": {"status": status}
    }
    for _ in range(2):
        response = client.post(URL, json={})
        assert response.status_code == 202
        assert response.json["status"] == status
    backend.index.assert_not_called()


@pytest.mark.parametrize("status", ["completed", "error"])
def test_get_exposes_finished_state(analysis_api, status):
    client, backend = analysis_api
    backend.get.side_effect = lambda **kwargs: {
        "_source": {"status": status, "error": "Diagnostic" if status == "error" else None}
    }
    response = client.get(URL)
    assert response.status_code == 200
    assert response.json["status"] == status
    if status == "error":
        assert response.json["error"] == "Diagnostic"
    backend.index.assert_not_called()


def test_wrong_cluster_prevents_writing(analysis_api):
    client, backend = analysis_api
    backend.info.return_value = {"cluster_name": "other"}
    assert client.post(URL, json={}).status_code == 503
    backend.index.assert_not_called()


def test_concurrent_creation_returns_conflict(analysis_api):
    client, backend = analysis_api
    backend.index.side_effect = ConflictError(
        "conflict", meta=SimpleNamespace(status=409), body={}
    )
    response = client.post(URL, json={})
    assert response.status_code == 409
    assert response.json["error"]["code"] == "REQUEST_CONFLICT"
