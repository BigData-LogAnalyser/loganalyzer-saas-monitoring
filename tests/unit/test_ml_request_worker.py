"""Vérifier la reprise et la protection des sources dans le worker NLP."""
from copy import deepcopy
import hashlib
import importlib.util
import json
from pathlib import Path
from urllib.error import HTTPError

import pytest


def canonical(value):
    return json.dumps(value, sort_keys=True).encode()


@pytest.fixture
def worker():
    path = Path(__file__).resolve().parents[2] / "checks/nlp_request_worker.py"
    spec = importlib.util.spec_from_file_location("tested_nlp_worker", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("initial_status", ["queued", "running"])
@pytest.mark.parametrize("scenario", [
    "success", "model_error", "source_changed", "write_conflict",
])
def test_request_processing(worker, monkeypatch, initial_status, scenario):
    index = worker.INDEX
    identifier = "worker-test"
    key = hashlib.sha256((index + "\0" + identifier).encode()).hexdigest()
    hit = {
        "_id": key, "_seq_no": 1, "_primary_term": 1,
        "_source": {
            "status": initial_status, "target_index": index,
            "log_id": identifier, "requested_at": "2026-12-19T00:00:00Z",
        },
    }
    source = {
        "message": "Connexion autorisée",
        "loganalyzer": {"upload_id": "test-import"},
    }
    original = deepcopy(source)
    stored = deepcopy(source)
    saved_jobs = []
    writes = []

    def save_job(current, job):
        saved_jobs.append(deepcopy(job))
        return {"_seq_no": 2, "_primary_term": 1}

    def call(endpoint, payload=None, method="GET"):
        if "/_update/" in endpoint:
            writes.append((endpoint, deepcopy(payload)))
            if scenario == "write_conflict":
                raise HTTPError(endpoint, 409, "Conflict", {}, None)
            stored["loganalyzer"]["nlp"] = deepcopy(
                payload["doc"]["loganalyzer"]["nlp"]
            )
            return {"result": "updated"}
        if "/_doc/" in endpoint:
            return {
                "_source": deepcopy(stored),
                "_seq_no": 7, "_primary_term": 3,
            }
        raise AssertionError(f"Appel inattendu : {endpoint}")

    class Enricher:
        def enrich(self, document):
            if scenario == "model_error":
                raise RuntimeError("Erreur simulée du modèle")
            result = deepcopy(document)
            if scenario == "source_changed":
                result["message"] = "Message modifié"
            result["loganalyzer"]["nlp"] = {"policy_id": "test-policy"}
            return result

    monkeypatch.setattr(worker, "verify_request_target", lambda target: None)
    monkeypatch.setattr(worker, "save_job", save_job)
    monkeypatch.setattr(worker, "call", call)

    worker.process(hit, Enricher(), canonical, lambda: None)

    assert saved_jobs[0]["status"] == "running"
    assert source == original
    assert hit["_source"]["status"] == initial_status

    if scenario == "success":
        assert saved_jobs[-1]["status"] == "completed"
        assert stored["message"] == original["message"]
        assert stored["loganalyzer"]["upload_id"] == "test-import"
        assert stored["loganalyzer"]["nlp"]["policy_id"] == "test-policy"
        assert len(writes) == 1
        assert "if_seq_no=7&if_primary_term=3" in writes[0][0]
    else:
        assert saved_jobs[-1]["status"] == "error"
        assert saved_jobs[-1]["error"]
        assert stored == original
        if scenario in {"model_error", "source_changed"}:
            assert not writes


def test_invalid_request_key_is_rejected_before_claim(worker, monkeypatch):
    monkeypatch.setattr(worker, "verify_request_target", lambda target: None)
    saved = []
    monkeypatch.setattr(worker, "save_job", lambda *args: saved.append(args))
    hit = {
        "_id": "incorrect",
        "_source": {"target_index": worker.INDEX, "log_id": "example"},
    }
    with pytest.raises(RuntimeError, match="Identifiant de demande incorrect"):
        worker.process(hit, None, canonical, lambda: None)
    assert not saved
