"""Diagnostiquer l'apprentissage et le déséquilibre des classes NLP v3."""

from collections import Counter
from datetime import datetime, timezone
from inspect import signature
import json
from pathlib import Path
import sys

import joblib
from scipy.sparse import csr_matrix, hstack
from sentence_transformers import SentenceTransformer
from sklearn.linear_model import LogisticRegression

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ml.text import normalize_message  # noqa: E402 - import après préparation de sys.path


BASE = Path.home() / ".local/state/loganalyzer/ml"


def read_jsonl(path):
    with path.open(encoding="utf-8") as source:
        return [json.loads(line) for line in source if line.strip()]


def save_json(path, value):
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def create_head(strength):
    parameters = {
        "class_weight": "balanced",
        "max_iter": 5000,
        "random_state": 39,
    }
    if "alpha" in signature(LogisticRegression).parameters:
        parameters["alpha"] = 1.0 / strength
    else:
        parameters["C"] = strength
    return LogisticRegression(**parameters)


def measure(name, topic_model, result_model, features, truth):
    topics = topic_model.predict(features)
    outcomes = result_model.predict(features)
    known_positions = [
        i for i, row in enumerate(truth) if row["known_type"]
    ]
    topic_correct = sum(
        topics[i] == truth[i]["topic"] for i in known_positions
    )
    outcome_correct = sum(
        outcomes[i] == truth[i]["result"] for i in known_positions
    )
    both_correct = sum(
        topics[i] == truth[i]["topic"]
        and outcomes[i] == truth[i]["result"]
        for i in known_positions
    )
    errors = [
        {
            "source_line": i + 1,
            "expected_topic": truth[i]["topic"],
            "expected_result": truth[i]["result"],
            "predicted_topic": str(topics[i]),
            "predicted_result": str(outcomes[i]),
        }
        for i in known_positions
        if topics[i] != truth[i]["topic"]
        or outcomes[i] != truth[i]["result"]
    ]

    print(
        f"{name} : sujet={topic_correct}/{len(known_positions)}, "
        f"résultat={outcome_correct}/{len(known_positions)}, "
        f"les deux={both_correct}/{len(known_positions)}"
    )
    return {
        "known_messages": len(known_positions),
        "topic_correct": int(topic_correct),
        "result_correct": int(outcome_correct),
        "both_correct": int(both_correct),
        "errors": errors,
    }


def main():
    corpus = BASE / "data/nlp-v3"
    train = read_jsonl(corpus / "train.jsonl")
    train_truth = read_jsonl(corpus / "train-truth.jsonl")
    validation = read_jsonl(corpus / "validation.jsonl")
    validation_truth = read_jsonl(corpus / "validation-truth.jsonl")

    for events, answers in (
        (train, train_truth), (validation, validation_truth)
    ):
        if len(events) != len(answers):
            raise SystemExit("Corpus mal aligné.")
        if any(
            row["source_line"] != i
            for i, row in enumerate(answers, start=1)
        ):
            raise SystemExit("Ordre des réponses incorrect.")

    saved = joblib.load(BASE / "models/nlp-v3/classifier.joblib")
    vectorizer = saved["vectorizer"]
    encoder = SentenceTransformer(
        str(BASE / "models/semantic-encoder-check"), device="cpu"
    )

    def features(events):
        texts = [normalize_message(row["message"]) for row in events]
        vectors = encoder.encode(
            texts, normalize_embeddings=True, convert_to_numpy=True
        )
        return hstack(
            [csr_matrix(vectors), vectorizer.transform(texts)],
            format="csr",
        )

    train_features = features(train)
    validation_features = features(validation)

    print("Répartition des résultats d'apprentissage :")
    distribution = dict(Counter(row["result"] for row in train_truth))
    print(distribution)

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    folder = BASE / "reports" / f"nlp-v3-diagnostic-{stamp}"
    folder.mkdir(parents=True, exist_ok=False)

    report = {
        "result_distribution": distribution,
        "experiments": {},
        "scope": "Diagnostic et sélection sur développement uniquement",
        "limitations": [
            "Aucune mesure de rejet des inconnus dans cette comparaison.",
            "Les variantes utilisent la même validation de développement.",
            "Un test indépendant reste nécessaire.",
        ],
    }

    print("\nModèle v3 actuel :")
    report["original_training"] = measure(
        "Apprentissage",
        saved["topic_model"], saved["result_model"],
        train_features, train_truth,
    )
    report["original_validation"] = measure(
        "Validation",
        saved["topic_model"], saved["result_model"],
        validation_features, validation_truth,
    )

    topic_labels = [row["topic"] for row in train_truth]
    result_labels = [row["result"] for row in train_truth]

    print("\nVariantes avec poids équilibrés :")
    for strength in (1.0, 10.0, 100.0):
        topic_model = create_head(strength)
        result_model = create_head(strength)
        topic_model.fit(train_features, topic_labels)
        result_model.fit(train_features, result_labels)

        name = f"balanced-strength-{strength:g}"
        training_metrics = measure(
            name + " — apprentissage",
            topic_model, result_model, train_features, train_truth,
        )
        validation_metrics = measure(
            name + " — validation",
            topic_model, result_model,
            validation_features, validation_truth,
        )
        report["experiments"][name] = {
            "training": training_metrics,
            "validation": validation_metrics,
        }
        joblib.dump({
            **saved,
            "topic_model": topic_model,
            "result_model": result_model,
        }, folder / f"{name}.joblib")

    save_json(folder / "diagnostic.json", report)
    proof = ROOT / "docs/ml/preuves/nlp"
    save_json(proof / "v3-training-diagnostic.json", report)

    print(f"\nRapport et modèles expérimentaux : {folder}")
    print("Modèle v3 original conservé. Aucune politique remplacée.")


if __name__ == "__main__":
    main()
