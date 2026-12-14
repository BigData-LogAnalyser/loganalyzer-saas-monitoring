"""Import des composants réels avec leur configuration de test."""
import importlib
import sys

import pytest

from generator import generate


@pytest.fixture
def tracker_module(monkeypatch, tmp_path):
    monkeypatch.setenv('ELASTICSEARCH_HOST', 'ci-elasticsearch')
    monkeypatch.setenv('ELASTICSEARCH_PORT', '9200')
    monkeypatch.setenv('MONGODB_HOST', 'ci-mongodb')
    monkeypatch.setenv('MONGODB_PORT', '27017')
    module = importlib.import_module('tracker.main')
    monkeypatch.setattr(module, 'UPLOAD_ROOT', tmp_path / 'uploads')
    monkeypatch.setattr(module, 'REJECTIONS', tmp_path / 'rejections.jsonl')
    return module


@pytest.fixture
def worker_module(monkeypatch):
    # Dans l'image worker, Docker copie generator/generate.py sous generate.py.
    # Charger le même module réel sans créer de copie ni extraire de fonctions.
    monkeypatch.setitem(sys.modules, 'generate', generate)
    return importlib.import_module('live_worker.main')
