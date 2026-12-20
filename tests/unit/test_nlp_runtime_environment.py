"""Contrôler l’isolation des environnements du worker NLP."""
import importlib.util
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[2]


def load_worker(monkeypatch, cluster):
    if cluster is None:
        monkeypatch.delenv("NLP_EXPECTED_CLUSTER", raising=False)
    else:
        monkeypatch.setenv("NLP_EXPECTED_CLUSTER", cluster)

    monkeypatch.syspath_prepend(str(ROOT / "checks"))
    spec = importlib.util.spec_from_file_location(
        "nlp_runtime_under_test",
        ROOT / "checks/nlp_request_worker.py",
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("cluster,expected", [
    (None, "loganalyzer-ml-nlp-requests-v1"),
    ("loganalyzer-ml", "loganalyzer-ml-nlp-requests-v1"),
    ("loganalyzer-staging", "loganalyzer-staging-nlp-requests-v1"),
    ("loganalyzer-production", "loganalyzer-production-nlp-requests-v1"),
])
def test_queue_isolated_by_environment(monkeypatch, cluster, expected):
    module = load_worker(monkeypatch, cluster)
    assert module.QUEUE == expected


@pytest.mark.parametrize("cluster", ["loganalyzer", "production", ""])
def test_unsupported_environment_rejected(monkeypatch, cluster):
    with pytest.raises(RuntimeError, match="non autorisé"):
        load_worker(monkeypatch, cluster)


def test_staging_does_not_require_demo_index(monkeypatch):
    module = load_worker(monkeypatch, "loganalyzer-staging")
    calls = []

    def backend(path):
        calls.append(path)
        return {"cluster_name": "loganalyzer-staging"}

    monkeypatch.setattr(module, "call", backend)
    module.verify_worker_environment()
    assert calls == ["/"]


def test_wrong_cluster_blocks_worker(monkeypatch):
    module = load_worker(monkeypatch, "loganalyzer-staging")
    monkeypatch.setattr(
        module, "call",
        lambda path: {"cluster_name": "loganalyzer-ml"},
    )
    with pytest.raises(RuntimeError, match="Cluster différent"):
        module.verify_worker_environment()


def test_staging_checks_target_mapping(monkeypatch):
    module = load_worker(monkeypatch, "loganalyzer-staging")
    index = "loganalyzer-logs-2026.12.19"

    def backend(path):
        if path == "/":
            return {"cluster_name": "loganalyzer-staging"}
        assert path == f"/{index}/_mapping"
        return {index: {"mappings": {"properties": {
            "loganalyzer": {"properties": {
                "nlp": {"properties": {
                    "policy_id": {"type": "keyword"},
                    "source_sha256": {"type": "keyword"},
                }},
            }},
        }}}}

    monkeypatch.setattr(module, "call", backend)
    module.verify_request_target(index)


def test_staging_rejects_missing_mapping(monkeypatch):
    module = load_worker(monkeypatch, "loganalyzer-staging")
    index = "loganalyzer-logs-2026.12.19"
    monkeypatch.setattr(module, "call", lambda path: (
        {"cluster_name": "loganalyzer-staging"}
        if path == "/" else {index: {"mappings": {}}}
    ))
    with pytest.raises(RuntimeError, match="Mapping NLP absent"):
        module.verify_request_target(index)


@pytest.mark.parametrize("actual_cluster", [
    "loganalyzer-ml",
    "loganalyzer-staging",
])
def test_production_worker_refuses_other_clusters(monkeypatch, actual_cluster):
    module = load_worker(monkeypatch, "loganalyzer-production")
    calls = []

    def backend(path):
        calls.append(path)
        return {"cluster_name": actual_cluster}

    monkeypatch.setattr(module, "call", backend)
    with pytest.raises(RuntimeError, match="Cluster différent"):
        module.verify_worker_environment()
    assert calls == ["/"]


def test_production_worker_accepts_its_own_cluster(monkeypatch):
    module = load_worker(monkeypatch, "loganalyzer-production")
    monkeypatch.setattr(module, "call", lambda path: {
        "cluster_name": "loganalyzer-production",
    })
    module.verify_worker_environment()
    assert module.QUEUE == "loganalyzer-production-nlp-requests-v1"
