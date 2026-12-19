"""Comparer deux modèles sur la validation avec une même politique de rejet."""
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import sys


import joblib
import numpy as np
from scipy.sparse import csr_matrix, hstack
from sentence_transformers import SentenceTransformer

os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["TRANSFORMERS_OFFLINE"] = "1"

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from ml.text import normalize_message  # noqa: E402


BASE = Path.home() / ".local/state/loganalyzer/ml"
CANDIDATE = "nlp-reviewed-candidate-20261219T023404672631Z"


def read_rows(path):
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def margin(model, features):
    probabilities = np.sort(model.predict_proba(features)[0])
    return float(probabilities[-1] - probabilities[-2])


def main():
    validation = read_rows(BASE / "data/nlp-balanced-v1/validation.jsonl")
    truth = read_rows(BASE / "data/nlp-balanced-v1/validation-truth.jsonl")
    if len(validation) != len(truth):
        raise RuntimeError("Validation mal alignée.")

    frozen = json.loads(
        (BASE / "reports/nlp-balanced-final-v1/frozen-policy.json")
        .read_text(encoding="utf-8")
    )
    policy = frozen["policy"]
    encoder = SentenceTransformer(
        str(BASE / "models/semantic-encoder-check"), device="cpu"
    )
    vectors = encoder.encode(
        [normalize_message(row["message"]) for row in validation],
        normalize_embeddings=True, convert_to_numpy=True,
    )

    reports = {}
    predictions = {}
    for name, version in (("active", "nlp-balanced-v1"), ("candidate", CANDIDATE)):
        model_path = BASE / "models" / version / "classifier.joblib"
        model_hash = hashlib.sha256(model_path.read_bytes()).hexdigest()
        if name == "active" and model_hash != frozen["classifier_sha256"]:
            raise RuntimeError("Le modèle actif diffère du candidat historiquement testé.")

        model = joblib.load(model_path)
        references = read_rows(BASE / "data" / version / "train.jsonl")
        labels = read_rows(BASE / "data" / version / "train-truth.jsonl")
        if len(references) != len(labels):
            raise RuntimeError("Références mal alignées.")

        reference_vectors = encoder.encode(
            [normalize_message(row["message"]) for row in references],
            normalize_embeddings=True, convert_to_numpy=True,
        )
        categories = np.array([row["category"] for row in labels])
        counts = {
            "known_total": 0, "known_raw_correct": 0,
            "known_correct_accepted": 0, "known_wrong_accepted": 0,
            "known_rejected": 0, "unknown_total": 0,
            "unknown_accepted": 0, "unknown_rejected": 0,
        }
        results = []

        for number, (event, expected) in enumerate(zip(validation, truth)):
            if expected["source_line"] != number + 1:
                raise RuntimeError("Étiquettes de validation mal alignées.")

            features = hstack([
                csr_matrix(vectors[number:number + 1]),
                model["vectorizer"].transform([normalize_message(event["message"])]),
            ], format="csr")
            topic_model = model["topic_model"]
            topic = str(topic_model.predict(features)[0])
            specialist = model["outcome_models"][topic]
            outcome = str(specialist.predict(features)[0])
            category = model["category_for_pair"][(topic, outcome)]
            positions = np.flatnonzero(categories == category)
            if not len(positions):
                raise RuntimeError("Catégorie sans référence.")

            similarity = float(
                (vectors[number] @ reference_vectors[positions].T).max()
            )
            accepted = (
                similarity >= policy["similarity_threshold"]
                and margin(topic_model, features) >= policy["topic_margin_threshold"]
                and margin(specialist, features) >= policy["result_margin_threshold"]
            )
            known = expected["known_type"]
            correct = category == expected["category"]
            if known:
                counts["known_total"] += 1
                counts["known_raw_correct"] += int(correct)
                counts["known_rejected"] += int(not accepted)
                counts["known_correct_accepted"] += int(accepted and correct)
                counts["known_wrong_accepted"] += int(accepted and not correct)
            else:
                counts["unknown_total"] += 1
                counts["unknown_accepted"] += int(accepted)
                counts["unknown_rejected"] += int(not accepted)

            results.append({
                "message": event["message"],
                "expected": expected["category"],
                "proposed": category,
                "accepted": accepted,
                "similarity": similarity,
            })

        reports[name] = {"version": version, "model_sha256": model_hash, **counts}
        predictions[name] = results
        print("\nMODÈLE :", name)
        print(json.dumps(counts, ensure_ascii=False, indent=2))

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    folder = ROOT / "docs/ml/preuves/nlp" / ("reviewed-comparison-" + stamp)
    folder.mkdir(parents=True, exist_ok=False)
    for filename, value in (
        ("metrics.json", {
            "scope": "Validation de développement déjà connue",
            "policy": policy,
            "models": reports,
            "active_model_changed": False,
            "final_test_used": False,
        }),
        ("predictions.json", predictions),
    ):
        (folder / filename).write_text(
            json.dumps(value, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    print("\nRapports :", folder)
    print("Aucun modèle remplacé ; aucun test final relancé.")


if __name__ == "__main__":
    main()
