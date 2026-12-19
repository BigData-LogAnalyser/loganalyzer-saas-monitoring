"""Tester les corpus de développement sans entraînement ni données persistantes."""
from collections import Counter
from copy import deepcopy
import hashlib
import importlib.util
import json
from pathlib import Path
import sys
from types import ModuleType

import pytest

from app.validation import validate_event


ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def load_generator(monkeypatch, tmp_path):
    # Ces tests utilisent normalize_message, mais jamais TF-IDF.
    # Isoler cette dépendance évite d'installer scikit-learn dans la CI légère.
    leaf = ModuleType("sklearn.feature_extraction.text")

    class UnusedVectorizer:
        def __init__(self, *args, **kwargs):
            raise AssertionError("TF-IDF ne doit pas être utilisé par ces tests.")

    leaf.TfidfVectorizer = UnusedVectorizer
    monkeypatch.setitem(sys.modules, "sklearn.feature_extraction.text", leaf)

    text_spec = importlib.util.spec_from_file_location("ml.text", ROOT / "ml/text.py")
    text_module = importlib.util.module_from_spec(text_spec)
    monkeypatch.setitem(sys.modules, "ml.text", text_module)
    text_spec.loader.exec_module(text_module)

    monkeypatch.syspath_prepend(str(ROOT / "app"))

    def load(name):
        path = ROOT / "generator" / (name + ".py")
        spec = importlib.util.spec_from_file_location("tested_" + name, path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        monkeypatch.setattr(module, "BASE", tmp_path / name)
        return module

    return load


def rows(path):
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


@pytest.mark.parametrize("name,train_count,validation_count,per_category,unknown", [
    ("build_nlp_balanced", 120, 42, 8, 12),
    ("build_nlp_v2", 36, 22, 6, 10),
    ("build_nlp_v3", 45, 23, 3, 8),
])
def test_corpus_contract_and_reproducibility(
    load_generator, monkeypatch, name,
    train_count, validation_count, per_category, unknown,
):
    module = load_generator(name)
    module.main()
    original_folder = module.BASE

    train = rows(original_folder / "train.jsonl")
    train_truth = rows(original_folder / "train-truth.jsonl")
    validation = rows(original_folder / "validation.jsonl")
    validation_truth = rows(original_folder / "validation-truth.jsonl")
    manifest = json.loads((original_folder / "manifest.json").read_text())

    assert len(train) == len(train_truth) == train_count
    assert len(validation) == len(validation_truth) == validation_count
    assert all(label["known_type"] for label in train_truth)
    assert sum(not label["known_type"] for label in validation_truth) == unknown
    assert set(Counter(label["category"] for label in train_truth).values()) == {per_category}

    known_categories = set(manifest["categories"])
    assert {label["category"] for label in train_truth} == known_categories
    assert {
        label["category"] for label in validation_truth if not label["known_type"]
    }.isdisjoint(known_categories)

    for events, labels in ((train, train_truth), (validation, validation_truth)):
        assert [label["source_line"] for label in labels] == list(range(1, len(labels) + 1))
        for event, label in zip(events, labels):
            assert not validate_event(event), event
            assert set(event) == {
                "timestamp", "level", "service", "message", "event_type",
            }
            if label["known_type"]:
                assert manifest["categories"][label["category"]] == {
                    "topic": label["topic"], "result": label["result"],
                }

    train_forms = {module.normalize_message(event["message"]) for event in train}
    validation_forms = {
        module.normalize_message(event["message"]) for event in validation
    }
    assert train_forms.isdisjoint(validation_forms)

    for filename, digest in manifest["files_sha256"].items():
        assert hashlib.sha256((original_folder / filename).read_bytes()).hexdigest() == digest

    original = {
        path.name: path.read_bytes() for path in original_folder.iterdir()
    }
    with pytest.raises(SystemExit, match="déjà"):
        module.main()
    assert original == {
        path.name: path.read_bytes() for path in original_folder.iterdir()
    }

    # Deux générations neuves doivent produire exactement les mêmes fichiers.
    monkeypatch.setattr(module, "BASE", original_folder.with_name(name + "-repeat"))
    module.main()
    repeated = {path.name: path.read_bytes() for path in module.BASE.iterdir()}
    assert original == repeated


@pytest.mark.parametrize("name", [
    "build_nlp_balanced", "build_nlp_v2", "build_nlp_v3",
])
def test_overlap_is_rejected_before_output_creation(load_generator, monkeypatch, name):
    module = load_generator(name)
    monkeypatch.setattr(module, "normalize_message", lambda message: "same-form")
    with pytest.raises(SystemExit):
        module.main()
    assert not module.BASE.exists()


def test_balanced_requires_ten_wordings(load_generator, monkeypatch):
    module = load_generator("build_nlp_balanced")
    data = deepcopy(module.DATA)
    category, topic, result, messages = data[0]
    data[0] = (category, topic, result, messages[:-1])
    monkeypatch.setattr(module, "DATA", data)
    with pytest.raises(SystemExit, match="Dix formulations"):
        module.main()
    assert not module.BASE.exists()


def test_balanced_rejects_duplicate_validation_wordings(load_generator, monkeypatch):
    module = load_generator("build_nlp_balanced")
    data = deepcopy(module.DATA)
    data[0][3][9] = data[0][3][8]
    monkeypatch.setattr(module, "DATA", data)
    with pytest.raises(SystemExit, match="Doublon de validation"):
        module.main()
    assert not module.BASE.exists()


def test_balanced_rejects_train_validation_overlap(load_generator, monkeypatch):
    module = load_generator("build_nlp_balanced")
    data = deepcopy(module.DATA)
    data[0][3][8] = data[0][3][0]
    monkeypatch.setattr(module, "DATA", data)
    with pytest.raises(SystemExit, match="Chevauchement"):
        module.main()
    assert not module.BASE.exists()


@pytest.mark.parametrize("name", ["build_nlp_balanced", "build_nlp_v3"])
def test_writer_rejects_invalid_events(load_generator, monkeypatch, name):
    module = load_generator(name)
    module.BASE.mkdir()
    monkeypatch.setattr(module, "validate_event", lambda event: ["invalid"])
    if name == "build_nlp_balanced":
        values = [{
            "message": "", "category": "auth_success",
            "topic": "authentication", "result": "success", "known_type": True,
        }]
        arguments = ("train", values, 39)
    else:
        values = [("auth_success", "authentication", "success", "", True)]
        arguments = ("train", values)
    with pytest.raises(SystemExit, match="invalide"):
        module.write_split(*arguments)


def test_v2_rejects_invalid_events_before_writing(load_generator, monkeypatch):
    module = load_generator("build_nlp_v2")
    import validation
    monkeypatch.setattr(validation, "validate_event", lambda event: ["invalid"])
    with pytest.raises(SystemExit, match="non conforme"):
        module.main()
    assert not module.BASE.exists()
