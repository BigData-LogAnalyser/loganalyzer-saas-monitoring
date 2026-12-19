"""Vérifier la conservation des corrections humaines et leur séparation du ML."""
from copy import deepcopy
from unittest.mock import MagicMock
from uuid import uuid4

from flask import Flask
import pymongo
from pymongo.errors import DuplicateKeyError, PyMongoError
import pytest

from app import log_actions


URL = "/api/v1/ml/message-review"
QUERY = {"index": "loganalyzer-logs-2099.01.01", "event_id": "event-1"}


@pytest.fixture(params=["laboratory", "staging"])
def reviews_api(monkeypatch, request):
    staging = request.param == "staging"
    monkeypatch.setenv(
        "NLP_EXPECTED_CLUSTER",
        "loganalyzer-staging" if staging else "loganalyzer-ml",
    )
    monkeypatch.setenv("NLP_REVIEWS_ENABLED", "1" if staging else "0")
    monkeypatch.setenv("NLP_DEMO_REQUESTS_ENABLED", "0" if staging else "1")
    monkeypatch.setenv(
        "MONGODB_DATABASE",
        "loganalyzer_staging" if staging else "loganalyzer_ml",
    )

    source = {
        "message": "Notification non envoyée",
        "event": {"id": "event-1"},
        "loganalyzer": {
            "nlp": {
                "policy_id": "test-policy",
                "suggested_category": "notification_failure",
            },
            "search_text": ["champ recalculé"],
        },
    }
    backend = MagicMock()
    backend.__enter__.return_value = backend
    backend.info.return_value = {
        "cluster_name": "loganalyzer-staging" if staging else "loganalyzer-ml",
    }
    backend.search.return_value = {
        "timed_out": False, "_shards": {"failed": 0},
        "hits": {
            "total": {"value": 1, "relation": "eq"},
            "hits": [{"_id": "log-1", "_source": source}],
        },
    }
    monkeypatch.setattr(log_actions, "elasticsearch_client", lambda: backend)

    rows = {}
    collection = MagicMock()

    def insert(row):
        if row["_id"] in rows:
            raise DuplicateKeyError("Demande déjà enregistrée")
        rows[row["_id"]] = deepcopy(row)

    def find(query, **kwargs):
        matches = [
            row for row in rows.values()
            if all(row.get(key) == value for key, value in query.items())
        ]
        return deepcopy(max(matches, key=lambda row: row["reviewed_at"])) if matches else None

    collection.insert_one.side_effect = insert
    collection.find_one.side_effect = find
    mongo = MagicMock()
    mongo.__enter__.return_value = mongo
    mongo.__getitem__.return_value.__getitem__.return_value = collection
    monkeypatch.setattr(pymongo, "MongoClient", lambda *args, **kwargs: mongo)

    app = Flask(__name__)
    app.config["TESTING"] = True
    log_actions.register_log_actions(app)
    return app.test_client(), rows, collection, backend, source


def payload(client, category="notification_failure"):
    response = client.get(URL, query_string=QUERY)
    assert response.status_code == 200
    return {
        "category": category,
        "source_sha256": response.json["source_sha256"],
        "request_id": str(uuid4()),
    }


def test_read_without_review_does_not_write(reviews_api):
    client, rows, collection, _, _ = reviews_api
    response = client.get(URL, query_string=QUERY)
    assert response.status_code == 200
    assert response.json["review"] is None
    assert not rows
    collection.insert_one.assert_not_called()


def test_saved_review_is_read_back_without_changing_log(reviews_api):
    client, rows, _, backend, source = reviews_api
    original = deepcopy(source)
    response = client.post(URL, query_string=QUERY, json=payload(client))
    assert response.status_code == 200
    assert len(rows) == 1
    saved = client.get(URL, query_string=QUERY).json["review"]
    assert saved["category"] == "notification_failure"
    assert saved["eligible_for_training"] is False
    assert saved["model_suggestion"] == "notification_failure"
    assert source == original
    backend.index.assert_not_called()
    backend.update.assert_not_called()


def test_same_request_is_not_duplicated(reviews_api):
    client, rows, _, _, _ = reviews_api
    body = payload(client)
    for _ in range(2):
        assert client.post(URL, query_string=QUERY, json=body).status_code == 200
    assert len(rows) == 1


def test_reusing_request_id_for_different_choice_is_refused(reviews_api):
    client, rows, _, _, _ = reviews_api
    body = payload(client)
    assert client.post(URL, query_string=QUERY, json=body).status_code == 200
    body["category"] = "undetermined"
    assert client.post(URL, query_string=QUERY, json=body).status_code == 409
    assert len(rows) == 1


def test_source_changed_since_opening_is_refused(reviews_api):
    client, rows, _, _, source = reviews_api
    body = payload(client)
    source["message"] = "Le message a changé"
    response = client.post(URL, query_string=QUERY, json=body)
    assert response.status_code == 409
    assert response.json["error"]["code"] == "SOURCE_CHANGED"
    assert not rows


@pytest.mark.parametrize("category", ["invented", "", None, []])
def test_invalid_category_is_refused(reviews_api, category):
    client, rows, _, _, _ = reviews_api
    body = payload(client)
    body["category"] = category
    assert client.post(URL, query_string=QUERY, json=body).status_code == 400
    assert not rows


def test_foreign_origin_is_refused(reviews_api):
    client, rows, _, _, _ = reviews_api
    response = client.post(
        URL, query_string=QUERY, json=payload(client),
        headers={"Origin": "https://example.invalid"},
    )
    assert response.status_code == 403
    assert not rows


def test_mongodb_failure_is_reported(reviews_api):
    client, _, collection, _, _ = reviews_api
    collection.find_one.side_effect = PyMongoError("MongoDB indisponible")
    assert client.get(URL, query_string=QUERY).status_code == 503


def test_production_database_is_not_modified(reviews_api, monkeypatch):
    client, rows, _, backend, _ = reviews_api
    monkeypatch.setenv("MONGODB_DATABASE", "loganalyzer_production")
    assert client.get(URL, query_string=QUERY).status_code == 404
    backend.search.assert_not_called()
    assert not rows


def test_reviews_use_the_database_of_their_environment(reviews_api):
    client, rows, _, backend, _ = reviews_api
    response = client.post(URL, query_string=QUERY, json=payload(client))
    assert response.status_code == 200
    staging = backend.info.return_value["cluster_name"] == "loganalyzer-staging"
    expected_database = "loganalyzer_staging" if staging else "loganalyzer_ml"
    mongo = pymongo.MongoClient()
    mongo.__getitem__.assert_called_with(expected_database)
    saved = next(iter(rows.values()))
    assert saved["eligible_for_training"] is False
    assert saved["scope"] == (
        "staging_without_authenticated_reviewer"
        if staging else "laboratory_without_authenticated_reviewer"
    )


def test_review_flag_disabled_prevents_backend_access(reviews_api, monkeypatch):
    client, rows, _, backend, _ = reviews_api
    monkeypatch.setenv("NLP_REVIEWS_ENABLED", "0")
    monkeypatch.setenv("NLP_DEMO_REQUESTS_ENABLED", "0")
    assert client.get(URL, query_string=QUERY).status_code == 404
    backend.info.assert_not_called()
    assert not rows


def test_reviews_refuse_the_wrong_elasticsearch_cluster(reviews_api):
    client, rows, collection, backend, _ = reviews_api
    backend.info.return_value = {"cluster_name": "unexpected"}
    assert client.get(URL, query_string=QUERY).status_code == 503
    collection.insert_one.assert_not_called()
    assert not rows


def test_review_database_must_match_the_expected_cluster(reviews_api, monkeypatch):
    client, rows, _, backend, _ = reviews_api
    staging = backend.info.return_value["cluster_name"] == "loganalyzer-staging"
    monkeypatch.setenv(
        "MONGODB_DATABASE",
        "loganalyzer_ml" if staging else "loganalyzer_staging",
    )
    assert client.get(URL, query_string=QUERY).status_code == 404
    backend.info.assert_not_called()
    assert not rows


def test_production_remains_disabled_even_with_review_flag(reviews_api, monkeypatch):
    client, rows, _, backend, _ = reviews_api
    monkeypatch.setenv("NLP_REVIEWS_ENABLED", "1")
    monkeypatch.setenv("NLP_EXPECTED_CLUSTER", "loganalyzer-production")
    monkeypatch.setenv("MONGODB_DATABASE", "loganalyzer_production")
    assert client.get(URL, query_string=QUERY).status_code == 404
    backend.info.assert_not_called()
    assert not rows


def test_new_choice_preserves_review_history(reviews_api):
    client, rows, _, _, source = reviews_api
    original = deepcopy(source)
    first = payload(client)
    assert client.post(URL, query_string=QUERY, json=first).status_code == 200
    second = payload(client, category="undetermined")
    assert client.post(URL, query_string=QUERY, json=second).status_code == 200
    assert len(rows) == 2
    saved = client.get(URL, query_string=QUERY).json["review"]
    assert saved["category"] == "undetermined"
    assert source == original
