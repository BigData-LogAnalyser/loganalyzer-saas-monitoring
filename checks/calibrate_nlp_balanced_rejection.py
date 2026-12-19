"""Comparer le rejet des inconnus pour le classificateur équilibré."""

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys

import joblib
import numpy as np
from scipy.sparse import csr_matrix, hstack
from sentence_transformers import SentenceTransformer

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


def gap(model, features):
    probabilities = np.sort(model.predict_proba(features), axis=1)
    return probabilities[:, -1] - probabilities[:, -2]


def load_split(corpus, split):
    events = read_jsonl(corpus / f"{split}.jsonl")
    truth = read_jsonl(corpus / f"{split}-truth.jsonl")
    if len(events) != len(truth):
        raise SystemExit("Corpus mal aligné.")
    for number, expected in enumerate(truth, start=1):
        if expected["source_line"] != number:
            raise SystemExit("Ordre des réponses incorrect.")
    return events, truth


def main():
    corpus = BASE / "data/nlp-balanced-v1"
    model_path = BASE / "models/nlp-balanced-v1/classifier.joblib"
    model = joblib.load(model_path)

    train, train_truth = load_split(corpus, "train")
    validation, truth = load_split(corpus, "validation")

    train_texts = [normalize_message(row["message"]) for row in train]
    validation_texts = [
        normalize_message(row["message"]) for row in validation
    ]

    encoder = SentenceTransformer(
        str(BASE / "models/semantic-encoder-check"), device="cpu"
    )
    train_vectors = encoder.encode(
        train_texts, normalize_embeddings=True, convert_to_numpy=True
    )
    vectors = encoder.encode(
        validation_texts, normalize_embeddings=True, convert_to_numpy=True
    )
    features = hstack([
        csr_matrix(vectors),
        model["vectorizer"].transform(validation_texts),
    ], format="csr")

    topics = model["topic_model"].predict(features)
    topic_gaps = gap(model["topic_model"], features)

    proposed = []
    result_gaps = []
    category_similarities = []

    for i, topic in enumerate(topics):
        specialist = model["outcome_models"][topic]
        outcome = specialist.predict(features[i:i + 1])[0]
        category = model["category_for_pair"][(topic, outcome)]

        positions = [
            j for j, expected in enumerate(train_truth)
            if expected["category"] == category
        ]
        if not positions:
            raise SystemExit("Catégorie sans exemple d'apprentissage.")

        similarity = float(
            (vectors[i] @ train_vectors[positions].T).max()
        )
        proposed.append(category)
        result_gaps.append(float(gap(
            specialist, features[i:i + 1]
        )[0]))
        category_similarities.append(similarity)

    known = np.array([row["known_type"] for row in truth])
    correct = np.array([
        category == expected["category"]
        for category, expected in zip(proposed, truth)
    ])
    similarities = np.array(category_similarities)
    result_gaps = np.array(result_gaps)
    known_count = int(known.sum())
    unknown_count = int((~known).sum())

    measurements = []
    for similarity_threshold in (0.0, 0.3, 0.4, 0.5, 0.6, 0.7):
        for topic_threshold in (0.0, 0.02, 0.05, 0.1):
            for result_threshold in (0.0, 0.02, 0.05, 0.1, 0.2):
                accepted = (
                    (similarities >= similarity_threshold)
                    & (topic_gaps >= topic_threshold)
                    & (result_gaps >= result_threshold)
                )

                known_correct = int(np.sum(known & accepted & correct))
                known_wrong = int(np.sum(known & accepted & ~correct))
                known_rejected = int(np.sum(known & ~accepted))
                unknown_accepted = int(np.sum(~known & accepted))
                unknown_rejected = unknown_count - unknown_accepted

                # Deux objectifs de même poids :
                # bien classer ET accepter les connus ;
                # rejeter les inconnus.
                score = (
                    known_correct / known_count
                    + unknown_rejected / unknown_count
                ) / 2

                measurements.append({
                    "similarity_threshold": similarity_threshold,
                    "topic_margin_threshold": topic_threshold,
                    "result_margin_threshold": result_threshold,
                    "known_correct_accepted": known_correct,
                    "known_wrong_accepted": known_wrong,
                    "known_rejected": known_rejected,
                    "unknown_accepted": unknown_accepted,
                    "unknown_rejected": unknown_rejected,
                    "balanced_development_score": score,
                })

    ranked = sorted(
        measurements,
        key=lambda row: (
            -row["balanced_development_score"],
            row["known_wrong_accepted"] + row["unknown_accepted"],
            row["similarity_threshold"],
            row["topic_margin_threshold"],
            row["result_margin_threshold"],
        ),
    )
    candidate = ranked[0]

    print("\nHuit compromis de développement :")
    for row in ranked[:8]:
        print(
            f"Similarité ≥ {row['similarity_threshold']:.2f}, "
            f"écart sujet ≥ {row['topic_margin_threshold']:.2f}, "
            f"écart résultat ≥ {row['result_margin_threshold']:.2f} : "
            f"{row['known_correct_accepted']}/{known_count} connus corrects ; "
            f"{row['known_wrong_accepted']} connus mal classés acceptés ; "
            f"{row['known_rejected']} connus rejetés ; "
            f"{row['unknown_accepted']}/{unknown_count} inconnus acceptés"
        )

    accepted = (
        (similarities >= candidate["similarity_threshold"])
        & (topic_gaps >= candidate["topic_margin_threshold"])
        & (result_gaps >= candidate["result_margin_threshold"])
    )
    predictions = []
    for i, (event, expected) in enumerate(zip(validation, truth)):
        predictions.append({
            "message": event["message"],
            "expected": expected,
            "proposed_category": proposed[i],
            "category_similarity": float(similarities[i]),
            "topic_margin": float(topic_gaps[i]),
            "result_margin": float(result_gaps[i]),
            "accepted_as_proposal": bool(accepted[i]),
        })

    print("\nErreurs et rejets du candidat :")
    for row in predictions:
        expected = row["expected"]
        problematic = (
            expected["known_type"]
            and (
                not row["accepted_as_proposal"]
                or row["proposed_category"] != expected["category"]
            )
        ) or (
            not expected["known_type"]
            and row["accepted_as_proposal"]
        )
        if problematic:
            action = (
                row["proposed_category"]
                if row["accepted_as_proposal"] else "REJETÉ"
            )
            print(f"{expected['category']} → {action} | {row['message']}")

    report = {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "classifier_sha256": hashlib.sha256(
            model_path.read_bytes()
        ).hexdigest(),
        "known_count": known_count,
        "unknown_count": unknown_count,
        "candidate_policy": candidate,
        "measurements": measurements,
        "limitations": [
            "Politique sélectionnée sur la validation de développement.",
            "La similarité ne constitue pas une preuve de résultat métier.",
            "Un rejet ne démontre pas à lui seul une nouveauté.",
            "Les écarts du classificateur ne sont pas calibrés.",
            "Un test indépendant reste nécessaire.",
        ],
    }

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    folder = BASE / "reports" / f"nlp-balanced-rejection-{stamp}"
    folder.mkdir(parents=True, exist_ok=False)
    save_json(folder / "comparison.json", report)
    save_json(folder / "predictions.json", predictions)

    proof = ROOT / "docs/ml/preuves/nlp"
    save_json(proof / "balanced-rejection-development.json", report)
    save_json(proof / "balanced-rejection-predictions.json", predictions)

    print(f"\nRapport : {folder}")
    print("Politique candidate enregistrée, mais non appliquée aux logs.")
    print("Modèle et règles de preuves structurées inchangés.")


if __name__ == "__main__":
    main()
