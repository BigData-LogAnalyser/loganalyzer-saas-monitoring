"""Vérifier la découverte des nouveaux imports sans traiter l’historique."""
import importlib.util
import json
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[2]
START = "2026-12-19T22:00:00+00:00"


@pytest.fixture
def worker(monkeypatch, tmp_path):
    monkeypatch.setenv("NLP_EXPECTED_CLUSTER", "loganalyzer-staging")
    path = ROOT / "checks/nlp_request_worker.py"
    spec = importlib.util.spec_from_file_location("tested_auto_imports", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "RUN_DIR", tmp_path)
    monkeypatch.setattr(module, "now", lambda: START)
    return module


def test_activation_is_preserved_after_restart(worker, monkeypatch):
    assert worker.auto_import_start() == START
    monkeypatch.setattr(worker, "now", lambda: "2026-12-20T10:00:00+00:00")
    assert worker.auto_import_start() == START


def test_activation_from_another_cluster_is_refused(worker):
    (worker.RUN_DIR / "auto-imports-start.json").write_text(json.dumps({
        "cluster": "loganalyzer-ml", "start": START,
    }))
    with pytest.raises(ValueError, match="cluster"):
        worker.auto_import_start()


def test_invalid_activation_is_not_silently_reset(worker):
    path = worker.RUN_DIR / "auto-imports-start.json"
    path.write_text('{"cluster":"loganalyzer-staging","start":"invalid"}')
    original = path.read_bytes()
    with pytest.raises(ValueError):
        worker.auto_import_start()
    assert path.read_bytes() == original


def test_all_services_require_an_activation_date(worker, monkeypatch):
    monkeypatch.setattr(worker, "call", lambda path: {
        "cluster_name": "loganalyzer-staging",
    })
    with pytest.raises(ValueError, match="activation"):
        worker.auto_enqueue()


@pytest.mark.parametrize("limit", [0, -1, 1001, True])
def test_invalid_batch_limit_is_rejected(worker, monkeypatch, limit):
    monkeypatch.setattr(worker, "call", lambda path: {
        "cluster_name": "loganalyzer-staging",
    })
    with pytest.raises(ValueError, match="limite"):
        worker.auto_enqueue(ingested_since=START, max_new=limit)


def test_discovery_uses_ingestion_date_without_service_filter(worker, monkeypatch):
    calls = []
    created = []
    index = "loganalyzer-logs-2026.12.14"

    def backend(path, body=None, method="GET"):
        calls.append((path, body, method))
        if path == "/":
            return {"cluster_name": "loganalyzer-staging"}
        if "_search?scroll=" in path:
            return {
                "_scroll_id": "scroll-1", "timed_out": False,
                "_shards": {"failed": 0},
                "hits": {"hits": [
                    {"_index": index, "_id": "import-a:1"},
                    {"_index": index, "_id": "import-b:1"},
                ]},
            }
        if "/_create/" in path:
            created.append(body)
            return {"result": "created"}
        if path == "/_search/scroll" and method == "POST":
            return {
                "_scroll_id": "scroll-1", "timed_out": False,
                "_shards": {"failed": 0}, "hits": {"hits": []},
            }
        if path == "/_search/scroll" and method == "DELETE":
            return {"succeeded": True}
        raise AssertionError(path)

    monkeypatch.setattr(worker, "call", backend)
    monkeypatch.setattr(worker, "verify_request_target", lambda target: None)
    assert worker.auto_enqueue(ingested_since=START) == 2
    search = next(body for path, body, method in calls if "_search?scroll=" in path)
    filters = search["query"]["bool"]["filter"]
    assert {"range": {"event.ingested": {"gte": START}}} in filters
    assert not any("service.name" in row.get("term", {}) for row in filters)
    assert {row["log_id"] for row in created} == {"import-a:1", "import-b:1"}
    assert all(row["target_index"] == index for row in created)
    assert calls[-1] == (
        "/_search/scroll", {"scroll_id": ["scroll-1"]}, "DELETE",
    )


def test_batch_limit_still_closes_scroll(worker, monkeypatch):
    writes = []
    cleared = []

    def backend(path, body=None, method="GET"):
        if path == "/":
            return {"cluster_name": "loganalyzer-staging"}
        if "_search?scroll=" in path:
            return {
                "_scroll_id": "scroll-1", "timed_out": False,
                "_shards": {"failed": 0},
                "hits": {"hits": [
                    {"_index": "loganalyzer-logs-2026.12.19", "_id": str(number)}
                    for number in range(5)
                ]},
            }
        if "/_create/" in path:
            writes.append(body)
            return {"result": "created"}
        if method == "DELETE":
            cleared.append(body)
            return {"succeeded": True}
        raise AssertionError(path)

    monkeypatch.setattr(worker, "call", backend)
    monkeypatch.setattr(worker, "verify_request_target", lambda target: None)
    assert worker.auto_enqueue(ingested_since=START, max_new=2) == 2
    assert len(writes) == 2
    assert cleared == [{"scroll_id": ["scroll-1"]}]


@pytest.mark.parametrize("cleanup_status", [404, 503])
def test_auto_import_cleanup_handles_only_missing_scroll(
    worker, monkeypatch, cleanup_status,
):
    from urllib.error import HTTPError

    calls = []

    def fake_call(path, body=None, method="GET"):
        calls.append((path, method))
        if path == "/" and method == "GET":
            return {"cluster_name": worker.EXPECTED_CLUSTER}
        if method == "DELETE" and path == "/_search/scroll":
            raise HTTPError(path, cleanup_status, "Cleanup failed", None, None)
        if method == "POST" and "/_search?" in path:
            return {
                "_scroll_id": "empty-scroll",
                "timed_out": False,
                "_shards": {"failed": 0},
                "hits": {"hits": []},
            }
        raise AssertionError((path, method))

    monkeypatch.setattr(worker, "call", fake_call)

    if cleanup_status == 404:
        assert worker.auto_enqueue(
            ingested_since="2026-12-19T22:00:00+00:00",
        ) == 0
    else:
        with pytest.raises(HTTPError) as caught:
            worker.auto_enqueue(
                ingested_since="2026-12-19T22:00:00+00:00",
            )
        assert caught.value.code == 503

    assert ("/_search/scroll", "DELETE") in calls
