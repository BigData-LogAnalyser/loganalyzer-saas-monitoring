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


@pytest.mark.parametrize("cluster", [
    "loganalyzer-staging", "loganalyzer-production",
])
@pytest.mark.parametrize("service", [
    "task-service", "report-service", "autre-service",
])
def test_environment_queues_a_dated_log_from_any_service(
    analysis_api, monkeypatch, service, cluster,
):
    import hashlib

    client, backend = analysis_api
    monkeypatch.setenv("NLP_REQUESTS_ENABLED", "1")
    monkeypatch.setenv("NLP_EXPECTED_CLUSTER", cluster)
    monkeypatch.delenv("NLP_DEMO_REQUESTS_ENABLED", raising=False)
    backend.info.return_value = {"cluster_name": cluster}
    staging_queue = cluster + "-nlp-requests-v1"
    target = "loganalyzer-logs-2026.12.14"
    backend.indices.get_mapping.return_value = {
        staging_queue: {"mappings": {
            "_meta": {"purpose": "scrum39-nlp-requests"},
        }},
    }

    def get_document(*, index, id):
        if index == staging_queue:
            raise NotFoundError(
                "absent", meta=SimpleNamespace(status=404), body={},
            )
        assert index == target
        return {"_source": {
            "message": "Événement à analyser", "service": {"name": service},
        }}

    backend.get.side_effect = get_document
    response = client.post(
        "/api/v1/logs/example/analysis?index=" + target, json={},
    )
    assert response.status_code == 202
    options = backend.index.call_args.kwargs
    assert options["index"] == staging_queue
    assert options["document"]["target_index"] == target
    expected = hashlib.sha256((target + "\0example").encode()).hexdigest()
    assert options["id"] == expected


def test_staging_refuses_a_connection_to_the_laboratory(analysis_api, monkeypatch):
    client, backend = analysis_api
    monkeypatch.setenv("NLP_REQUESTS_ENABLED", "1")
    monkeypatch.setenv("NLP_EXPECTED_CLUSTER", "loganalyzer-staging")
    backend.info.return_value = {"cluster_name": "loganalyzer-ml"}
    response = client.post(
        "/api/v1/logs/example/analysis?index=loganalyzer-logs-2026.12.14",
        json={},
    )
    assert response.status_code == 503
    backend.index.assert_not_called()


@pytest.mark.parametrize("has_analysis", [False, True])
def test_detail_exposes_analysis_only_when_missing(
    analysis_api, monkeypatch, has_analysis,
):
    client, backend = analysis_api
    monkeypatch.setenv("NLP_REQUESTS_ENABLED", "1")
    monkeypatch.setenv("NLP_EXPECTED_CLUSTER", "loganalyzer-staging")
    source = {"message": "Message de test", "loganalyzer": {}}
    if has_analysis:
        source["loganalyzer"]["nlp"] = {"decision": "undetermined"}
    backend.search.return_value = {
        "timed_out": False, "_shards": {"failed": 0},
        "hits": {
            "total": {"value": 1, "relation": "eq"},
            "hits": [{
                "_id": "example", "_index": "loganalyzer-logs-2026.12.14",
                "_source": source,
            }],
        },
    }
    response = client.get(
        "/api/v1/logs/example?index=loganalyzer-logs-2026.12.14",
    )
    assert response.status_code == 200
    assert response.json["analysis_available"] is (not has_analysis)


@pytest.mark.parametrize("actual_cluster", [
    "loganalyzer-ml", "loganalyzer-staging",
])
def test_production_api_refuses_other_clusters(
    analysis_api, monkeypatch, actual_cluster,
):
    client, backend = analysis_api
    monkeypatch.setenv("NLP_REQUESTS_ENABLED", "1")
    monkeypatch.setenv("NLP_EXPECTED_CLUSTER", "loganalyzer-production")
    monkeypatch.delenv("NLP_DEMO_REQUESTS_ENABLED", raising=False)
    backend.info.return_value = {"cluster_name": actual_cluster}
    response = client.post(URL, json={})
    assert response.status_code == 503
    backend.index.assert_not_called()


def test_production_analysis_requires_explicit_activation(
    analysis_api, monkeypatch,
):
    client, backend = analysis_api
    monkeypatch.setenv("NLP_EXPECTED_CLUSTER", "loganalyzer-production")
    monkeypatch.delenv("NLP_REQUESTS_ENABLED", raising=False)
    monkeypatch.delenv("NLP_DEMO_REQUESTS_ENABLED", raising=False)
    assert client.post(URL, json={}).status_code == 404
    backend.info.assert_not_called()
    backend.index.assert_not_called()
