"""Tester les lots historiques sans Elasticsearch ni modèle NLP."""
from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import sys
from types import SimpleNamespace
from urllib.error import HTTPError

import pytest


ROOT = Path(__file__).resolve().parents[2]
INDEX = "loganalyzer-logs-2026.12.14"
START = "2026-12-19T22:00:00+00:00"


@pytest.fixture
def batch(monkeypatch, tmp_path):
    state = {
        "source": {
            "message": "Connexion autorisée pour utilisateur=alice",
            "event": {"ingested": "2026-12-14T10:00:00+00:00"},
            "loganalyzer": {"upload_id": "old-import"},
        },
        "keys": set(), "writes": [], "queue_checks": [],
    }
    (tmp_path / "auto-imports-start.json").write_text(json.dumps({
        "cluster": "loganalyzer-staging", "start": START,
    }), encoding="utf-8")

    def call(path, body=None, method="GET"):
        if "/_search?" in path:
            return {
                "timed_out": False, "_shards": {"failed": 0},
                "hits": {"hits": [{
                    "_id": "old-import:1",
                    "_source": deepcopy(state["source"]),
                }]},
            }
        if "/_doc/" in path:
            return {"_source": deepcopy(state["source"])}
        if "/_create/" in path and method == "PUT":
            if path in state["keys"]:
                raise HTTPError(path, 409, "Exists", None, None)
            state["keys"].add(path)
            state["writes"].append(deepcopy(body))
            return {"result": "created"}
        raise AssertionError((path, method))

    worker = SimpleNamespace(
        EXPECTED_CLUSTER="loganalyzer-staging",
        RUN_DIR=tmp_path,
        QUEUE="loganalyzer-staging-nlp-requests-v1",
        call=call,
        now=lambda: START,
        without_search_fields=deepcopy,
        verify_request_target=lambda index: None,
        ensure_queue=lambda: state["queue_checks"].append(True),
    )
    monkeypatch.setitem(sys.modules, "nlp_request_worker", worker)
    spec = importlib.util.spec_from_file_location(
        "tested_staging_batch", ROOT / "checks/staging_nlp_batch.py",
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module, worker, state


def test_preview_saves_plan_without_creating_requests(batch):
    module, worker, state = batch
    module.run(INDEX, 20)
    path = worker.RUN_DIR / "nlp-batches" / f"{INDEX}.json"
    original = path.read_bytes()
    module.run(INDEX, 20)
    assert path.read_bytes() == original
    assert json.loads(original)["documents"][0]["id"] == "old-import:1"
    assert state["writes"] == []
    assert state["queue_checks"] == []


def test_apply_requires_an_existing_plan(batch):
    module, _, state = batch
    with pytest.raises(RuntimeError, match="Préparez"):
        module.run(INDEX, 20, apply=True)
    assert state["writes"] == []


def test_apply_creates_one_request_and_restart_does_not_duplicate(batch):
    module, _, state = batch
    module.run(INDEX, 20)
    module.run(INDEX, 20, apply=True)
    module.run(INDEX, 20, apply=True)
    assert state["writes"] == [{
        "status": "queued", "target_index": INDEX,
        "log_id": "old-import:1", "requested_at": START,
    }]


def test_existing_analysis_is_preserved(batch):
    module, _, state = batch
    module.run(INDEX, 20)
    state["source"]["loganalyzer"]["nlp"] = {"policy_id": "existing"}
    original = deepcopy(state["source"])
    module.run(INDEX, 20, apply=True)
    assert state["writes"] == []
    assert state["source"] == original


def test_changed_source_is_refused_before_queue_creation(batch):
    module, _, state = batch
    module.run(INDEX, 20)
    state["source"]["message"] = "Message modifié"
    with pytest.raises(RuntimeError, match="Source modifiée"):
        module.run(INDEX, 20, apply=True)
    assert state["writes"] == []
    assert state["queue_checks"] == []


def test_production_is_refused(batch):
    module, worker, state = batch
    worker.EXPECTED_CLUSTER = "loganalyzer-production"
    with pytest.raises(RuntimeError, match="staging"):
        module.run(INDEX, 20)
    assert state["writes"] == []


@pytest.mark.parametrize("limit", [0, 21, True])
def test_invalid_limit_is_refused(batch, limit):
    module, _, state = batch
    with pytest.raises(ValueError, match="Limite"):
        module.run(INDEX, limit)
    assert state["writes"] == []


def test_recent_import_is_not_selected_as_historical(batch):
    module, worker, state = batch
    state["source"]["event"]["ingested"] = START
    module.run(INDEX, 20)
    assert not (worker.RUN_DIR / "nlp-batches" / f"{INDEX}.json").exists()
    assert state["writes"] == []
