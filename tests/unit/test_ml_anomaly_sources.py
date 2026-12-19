"""Vérifier le périmètre des événements sources d’une anomalie."""
import json
from unittest.mock import MagicMock

from flask import Flask
import pytest

from app import log_actions


JOB = "loganalyzer-http-latency-5m-v1"
URL = "/api/v1/ml/anomaly-sources"


@pytest.fixture
def sources_api(monkeypatch, tmp_path):
    folder = tmp_path / "static"
    (folder / "ml").mkdir(parents=True)
    catalog = {"jobs": [{
        "job_id": JOB,
        "records": [{
            "timestamp": 1795082400000,
            "bucket_span": 300,
            "partition_field_name": "service.name",
            "partition_field_value": "task-service",
        }],
        "datafeeds": [{
            "indices": ["loganalyzer-logs-ml-validation-v1"],
            "query": {"term": {"event.dataset": "saas.http"}},
        }],
    }]}
    (folder / "ml/anomalies.json").write_text(json.dumps(catalog))

    backend = MagicMock()
    backend.__enter__.return_value = backend
    backend.info.return_value = {"cluster_name": "loganalyzer-ml"}
    backend.search.return_value = {
        "timed_out": False,
        "_shards": {"failed": 0},
        "hits": {"total": {"value": 0, "relation": "eq"}, "hits": []},
    }
    monkeypatch.setattr(log_actions, "elasticsearch_client", lambda: backend)

    app = Flask(__name__, static_folder=str(folder))
    app.config["TESTING"] = True
    log_actions.register_log_actions(app)
    return app.test_client(), backend


def test_sources_use_exact_service_time_and_indices(sources_api):
    client, backend = sources_api
    response = client.get(URL, query_string={"job": JOB, "record": 0, "page": 1})
    assert response.status_code == 200
    assert response.json["source_kind"] == "Logs sources"
    options = backend.search.call_args.kwargs
    assert options["index"] == ["loganalyzer-logs-ml-validation-v1"]
    assert options["allow_partial_search_results"] is False
    assert options["query"]["bool"]["filter"] == [
        {"term": {"event.dataset": "saas.http"}},
        {"range": {"@timestamp": {
            "gte": 1795082400000, "lt": 1795082700000,
        }}},
        {"term": {"service.name": "task-service"}},
    ]


def test_second_page_has_correct_offset(sources_api):
    client, backend = sources_api
    response = client.get(URL, query_string={"job": JOB, "record": 0, "page": 2})
    assert response.status_code == 200
    assert backend.search.call_args.kwargs["from_"] == 50


@pytest.mark.parametrize("query", [
    {"job": JOB, "record": -1, "page": 1},
    {"job": JOB, "record": 0, "page": 0},
    {"job": JOB, "record": 0, "page": 201},
    {"job": JOB, "record": 0, "page": 1, "index": "other"},
])
def test_invalid_parameters_do_not_query_elasticsearch(sources_api, query):
    client, backend = sources_api
    assert client.get(URL, query_string=query).status_code == 400
    backend.search.assert_not_called()


def test_unknown_job_does_not_query_elasticsearch(sources_api):
    client, backend = sources_api
    response = client.get(URL, query_string={
        "job": "other", "record": 0, "page": 1,
    })
    assert response.status_code == 404
    backend.search.assert_not_called()


def test_partial_results_are_not_displayed(sources_api):
    client, backend = sources_api
    backend.search.return_value["timed_out"] = True
    response = client.get(URL, query_string={"job": JOB, "record": 0, "page": 1})
    assert response.status_code == 503
    assert "items" not in response.json


def test_other_cluster_is_refused(sources_api):
    client, backend = sources_api
    backend.info.return_value = {"cluster_name": "loganalyzer-production"}
    response = client.get(URL, query_string={"job": JOB, "record": 0, "page": 1})
    assert response.status_code == 503
    backend.search.assert_not_called()
