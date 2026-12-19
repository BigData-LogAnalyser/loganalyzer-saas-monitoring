"""Construire les groupes NLP et les évaluer sur la validation."""

from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys

import joblib
from sklearn.metrics import adjusted_rand_score

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ml.messages import assign_groups, fit_groups  # noqa: E402 - import après préparation de sys.path


BASE = Path.home() / ".local/state/loganalyzer/ml"
CORPUS = BASE / "data/nlp-v1"


def read_jsonl(path):
    with path.open(encoding="utf-8") as source:
        return [json.loads(line) for line in source if line.strip()]


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    destination = BASE / "models/nlp-groups-v1"
    if destination.exists():
        raise SystemExit(
            "nlp-groups-v1 existe déjà : aucun fichier remplacé."
        )

    train_path = CORPUS / "train.jsonl"
    validation_path = CORPUS / "validation.jsonl"
    train = read_jsonl(train_path)
    validation = read_jsonl(validation_path)

    vectorizer = joblib.load(
        BASE / "models/nlp-tfidf-v1/vectorizer.joblib"
    )
    model = fit_groups(
        vectorizer,
        [event["message"] for event in train],
        distance_threshold=0.30,
    )
    predictions = assign_groups(
        model,
        [event["message"] for event in validation],
        minimum_similarity=0.65,
    )

    # Les réponses attendues servent uniquement à l'évaluation.
    truth = read_jsonl(CORPUS / "validation-truth.jsonl")
    if len(truth) != len(predictions):
        raise SystemExit("Nombre de réponses attendues incorrect.")

    correct_new = 0
    false_new = 0
    missed_new = 0
    expected_groups = []
    predicted_groups = []

    for number, (expected, predicted) in enumerate(
        zip(truth, predictions), start=1
    ):
        if expected["source_line"] != number:
            raise SystemExit("Ordre des réponses attendues incorrect.")

        actually_new = not expected["known_type"]
        predicted_new = predicted["potentially_novel"]

        correct_new += int(actually_new and predicted_new)
        false_new += int(not actually_new and predicted_new)
        missed_new += int(actually_new and not predicted_new)

        if not actually_new:
            expected_groups.append(expected["template_id"])
            group = predicted["group_id"]
            predicted_groups.append(-1 if group is None else group)

    precision = (
        correct_new / (correct_new + false_new)
        if correct_new + false_new else None
    )
    recall = (
        correct_new / (correct_new + missed_new)
        if correct_new + missed_new else None
    )
    grouping_score = adjusted_rand_score(
        expected_groups, predicted_groups
    )

    report = {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "training_sha256": sha256(train_path),
        "validation_sha256": sha256(validation_path),
        "grouping_code_sha256": sha256(ROOT / "ml/messages.py"),
        "distance_threshold": 0.30,
        "minimum_similarity": 0.65,
        "groups": len(model["groups"]),
        "novelty": {
            "correct": correct_new,
            "false_alerts": false_new,
            "missed": missed_new,
            "precision": precision,
            "recall": recall,
        },
        "known_templates_adjusted_rand_score": grouping_score,
    }

    destination.mkdir(parents=True, exist_ok=False)
    joblib.dump(model, destination / "groups.joblib")

    for filename, value in (
        ("manifest.json", report),
        ("groups.json", model["groups"]),
        ("validation-predictions.json", predictions),
    ):
        (destination / filename).write_text(
            json.dumps(value, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    print(f"Groupes construits : {len(model['groups'])}")
    for group in model["groups"]:
        print(f"\nGroupe {group['group_id']} :")
        for text in group["normalized_templates"]:
            print(f"  {text}")

    print(f"\nNouveaux messages correctement repérés : {correct_new}")
    print(f"Messages connus signalés comme nouveaux : {false_new}")
    print(f"Nouveaux messages manqués : {missed_new}")
    print(f"Qualité du regroupement ARI : {grouping_score:.3f}")

    distribution = dict(Counter(
        row["group_id"] for row in predictions
    ))
    print(f"Répartition de validation : {distribution}")
    print(f"Résultats enregistrés : {destination}")
    print("Aucun corpus de test final utilisé.")


if __name__ == "__main__":
    main()
