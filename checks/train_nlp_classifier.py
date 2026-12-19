"""Entraîner une classification supervisée des messages connus."""

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import subprocess
import sys

import joblib
from sentence_transformers import SentenceTransformer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import classification_report, confusion_matrix

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ml.text import normalize_message  # noqa: E402 - import après préparation de sys.path


BASE = Path.home() / ".local/state/loganalyzer/ml"


def read_jsonl(path):
    with path.open(encoding="utf-8") as source:
        return [json.loads(line) for line in source if line.strip()]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save_json(path, value):
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def load_labeled(corpus, split):
    events = read_jsonl(corpus / f"{split}.jsonl")
    truth = read_jsonl(corpus / f"{split}-truth.jsonl")
    if not events or len(events) != len(truth):
        raise SystemExit(f"Corpus {split} vide ou mal aligné.")
    for number, expected in enumerate(truth, start=1):
        if expected["source_line"] != number:
            raise SystemExit(f"Ordre incorrect dans {split}.")
    return events, truth


def main():
    destination = BASE / "models/nlp-classifier-v1"
    if destination.exists():
        raise SystemExit("Classificateur déjà présent : aucun remplacement.")

    corpus = BASE / "data/nlp-v1"
    train, train_truth = load_labeled(corpus, "train")
    validation, validation_truth = load_labeled(corpus, "validation")

    # Dédupliquer après normalisation évite de compter les valeurs
    # variables comme des exemples linguistiques indépendants.
    labeled = {}
    for event, expected in zip(train, train_truth):
        if not expected["known_type"]:
            raise SystemExit("Type nouveau inattendu dans l'apprentissage.")
        text = normalize_message(event["message"])
        category = expected["category"]
        if text in labeled and labeled[text] != category:
            raise SystemExit("Une formulation possède deux catégories.")
        labeled[text] = category

    texts = sorted(labeled)
    labels = [labeled[text] for text in texts]

    encoder_path = BASE / "models/semantic-encoder-check"
    encoder = SentenceTransformer(str(encoder_path), device="cpu")
    vectors = encoder.encode(
        texts,
        normalize_embeddings=True,
        convert_to_numpy=True,
    )

    classifier = LogisticRegression(
        C=1.0,
        max_iter=2000,
        random_state=39,
    )
    classifier.fit(vectors, labels)

    # La mesure de classification porte uniquement sur les types connus.
    known = [
        (event, expected)
        for event, expected in zip(validation, validation_truth)
        if expected["known_type"]
    ]
    validation_vectors = encoder.encode(
        [normalize_message(event["message"]) for event, _ in known],
        normalize_embeddings=True,
        convert_to_numpy=True,
    )
    actual = [expected["category"] for _, expected in known]
    predicted = classifier.predict(validation_vectors)

    classes = list(classifier.classes_)
    metrics = classification_report(
        actual,
        predicted,
        labels=classes,
        output_dict=True,
        zero_division=0,
    )
    matrix = confusion_matrix(
        actual, predicted, labels=classes
    ).tolist()

    report = {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "training_events": len(train),
        "distinct_training_formulations": len(texts),
        "validation_known_messages": len(known),
        "validation_unknown_messages_excluded": (
            len(validation) - len(known)
        ),
        "classes": classes,
        "classification_metrics": metrics,
        "confusion_matrix": matrix,
        "parameters": {"C": 1.0, "max_iter": 2000, "random_state": 39},
        "corpus_sha256": {
            name: digest(corpus / name)
            for name in (
                "train.jsonl", "train-truth.jsonl",
                "validation.jsonl", "validation-truth.jsonl",
            )
        },
        "encoder_files_sha256": {
            path.relative_to(encoder_path).as_posix(): digest(path)
            for path in sorted(encoder_path.rglob("*"))
            if path.is_file()
        },
        "normalization_sha256": digest(ROOT / "ml/text.py"),
        "script_sha256": digest(Path(__file__)),
        "limitation": (
            "La validation connue reprend les formulations apprises. "
            "Elle ne démontre pas la généralisation aux reformulations."
        ),
    }

    destination.mkdir(parents=True, exist_ok=False)
    joblib.dump(classifier, destination / "classifier.joblib")
    save_json(destination / "manifest.json", report)

    dependencies = subprocess.check_output(
        [sys.executable, "-m", "pip", "freeze"], text=True
    )
    (destination / "environment.txt").write_text(
        dependencies, encoding="utf-8"
    )

    proof = ROOT / "docs/ml/preuves/nlp"
    proof.mkdir(parents=True, exist_ok=True)
    save_json(proof / "classifier-validation.json", report)

    print(f"Formulations d'apprentissage distinctes : {len(texts)}")
    print(f"Catégories : {', '.join(classes)}")
    print(f"Messages connus évalués : {len(known)}")
    print(
        classification_report(
            actual, predicted, labels=classes,
            zero_division=0, digits=3,
        )
    )
    print(f"Classificateur conservé : {destination}")
    print("Aucun corpus de test utilisé.")
    print("Aucun tag appliqué aux logs indexés.")


if __name__ == "__main__":
    main()
