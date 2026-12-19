"""Apprendre séparément le sujet et le résultat, puis évaluer le rejet."""

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import subprocess
import sys

import joblib
import numpy as np
from scipy.sparse import csr_matrix, hstack
from sentence_transformers import SentenceTransformer
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression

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


def load_split(corpus, split):
    events = read_jsonl(corpus / f"{split}.jsonl")
    truth = read_jsonl(corpus / f"{split}-truth.jsonl")
    if not events or len(events) != len(truth):
        raise SystemExit("Corpus vide ou mal aligné.")
    for number, row in enumerate(truth, start=1):
        if row["source_line"] != number:
            raise SystemExit("Ordre des réponses incorrect.")
    return events, truth


def fit_head(features, labels):
    # Compatibilité avec les versions utilisant C ou son remplaçant alpha.
    from inspect import signature

    parameters = {"max_iter": 2000, "random_state": 39}
    if "alpha" in signature(LogisticRegression).parameters:
        parameters["alpha"] = 1.0
    else:
        parameters["C"] = 1.0
    model = LogisticRegression(**parameters)
    model.fit(features, labels)
    return model


def margin(model, features):
    probabilities = np.sort(model.predict_proba(features), axis=1)
    return probabilities[:, -1] - probabilities[:, -2]


def main():
    corpus = BASE / "data/nlp-v3"
    destination = BASE / "models/nlp-v3"
    if destination.exists():
        raise SystemExit("Modèle v3 déjà présent : aucun remplacement.")

    manifest = json.loads(
        (corpus / "manifest.json").read_text(encoding="utf-8")
    )
    for filename, expected in manifest["files_sha256"].items():
        if digest(corpus / filename) != expected:
            raise SystemExit(f"Corpus modifié : {filename}")

    train, train_truth = load_split(corpus, "train")
    validation, validation_truth = load_split(corpus, "validation")
    train_text = [normalize_message(row["message"]) for row in train]
    validation_text = [
        normalize_message(row["message"]) for row in validation
    ]

    encoder_path = BASE / "models/semantic-encoder-check"
    encoder = SentenceTransformer(str(encoder_path), device="cpu")
    train_vectors = encoder.encode(
        train_text, normalize_embeddings=True, convert_to_numpy=True
    )
    validation_vectors = encoder.encode(
        validation_text, normalize_embeddings=True, convert_to_numpy=True
    )

    # Le vocabulaire est appris exclusivement sur l'apprentissage.
    vectorizer = TfidfVectorizer(
        strip_accents="unicode",
        ngram_range=(1, 2),
        sublinear_tf=True,
    )
    train_words = vectorizer.fit_transform(train_text)
    validation_words = vectorizer.transform(validation_text)

    train_features = hstack(
        [csr_matrix(train_vectors), train_words], format="csr"
    )
    validation_features = hstack(
        [csr_matrix(validation_vectors), validation_words], format="csr"
    )

    topic_model = fit_head(
        train_features, [row["topic"] for row in train_truth]
    )
    result_model = fit_head(
        train_features, [row["result"] for row in train_truth]
    )

    topics = topic_model.predict(validation_features)
    outcomes = result_model.predict(validation_features)
    confidence_gaps = np.minimum(
        margin(topic_model, validation_features),
        margin(result_model, validation_features),
    )
    similarities = (validation_vectors @ train_vectors.T).max(axis=1)

    mapping = {
        (value["topic"], value["result"]): category
        for category, value in manifest["categories"].items()
    }
    proposed = [
        mapping.get((topic, outcome))
        for topic, outcome in zip(topics, outcomes)
    ]
    known = np.array([
        row["known_type"] for row in validation_truth
    ])

    print("Propositions avant rejet :")
    for expected, topic, outcome, category, similarity, gap in zip(
        validation_truth, topics, outcomes, proposed,
        similarities, confidence_gaps,
    ):
        print(
            f"{expected['category']} → {topic}/{outcome} "
            f"→ {category or 'combinaison inconnue'} | "
            f"similarité={similarity:.3f}, écart={gap:.3f}"
        )

    measurements = []
    for similarity_threshold in (0.0, 0.3, 0.4, 0.5, 0.6, 0.7):
        for margin_threshold in (0.0, 0.02, 0.05, 0.1, 0.2):
            accepted = [
                category is not None
                and similarities[i] >= similarity_threshold
                and confidence_gaps[i] >= margin_threshold
                for i, category in enumerate(proposed)
            ]
            correct = sum(
                accepted[i] and proposed[i] == row["category"]
                for i, row in enumerate(validation_truth)
                if row["known_type"]
            )
            wrong_known = sum(
                accepted[i] and proposed[i] != row["category"]
                for i, row in enumerate(validation_truth)
                if row["known_type"]
            )
            rejected_known = sum(
                not accepted[i] for i in range(len(known)) if known[i]
            )
            accepted_unknown = sum(
                accepted[i] for i in range(len(known)) if not known[i]
            )
            # Même poids pour la réussite sur les connus et le rejet
            # des inconnus, malgré leurs effectifs différents.
            balanced_score = (
                correct / int(known.sum())
                + (int((~known).sum()) - accepted_unknown)
                / int((~known).sum())
            ) / 2
            measurements.append({
                "similarity_threshold": similarity_threshold,
                "margin_threshold": margin_threshold,
                "known_correct": int(correct),
                "known_wrong_accepted": int(wrong_known),
                "known_rejected": int(rejected_known),
                "unknown_accepted": int(accepted_unknown),
                "balanced_development_score": balanced_score,
            })

    ranked = sorted(
        measurements,
        key=lambda row: (
            -row["balanced_development_score"],
            row["unknown_accepted"],
            row["similarity_threshold"],
            row["margin_threshold"],
        ),
    )
    candidate = ranked[0]

    print("\nCinq compromis de développement :")
    for row in ranked[:5]:
        print(
            f"Similarité ≥ {row['similarity_threshold']:.2f}, "
            f"écart ≥ {row['margin_threshold']:.2f} : "
            f"{row['known_correct']}/{int(known.sum())} connus corrects ; "
            f"{row['known_wrong_accepted']} connus mal classés acceptés ; "
            f"{row['known_rejected']} connus rejetés ; "
            f"{row['unknown_accepted']}/{int((~known).sum())} inconnus acceptés"
        )

    destination.mkdir(parents=True, exist_ok=False)
    joblib.dump({
        "vectorizer": vectorizer,
        "topic_model": topic_model,
        "result_model": result_model,
        "category_mapping": mapping,
    }, destination / "classifier.joblib")
    np.save(destination / "reference-vectors.npy", train_vectors)

    predictions = [
        {
            "source_line": i + 1,
            "message": validation[i]["message"],
            "expected": validation_truth[i],
            "proposed_topic": str(topics[i]),
            "proposed_result": str(outcomes[i]),
            "proposed_category": proposed[i],
            "similarity": float(similarities[i]),
            "minimum_classification_margin": float(confidence_gaps[i]),
        }
        for i in range(len(validation))
    ]
    report = {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "purpose": "development_validation",
        "candidate_policy": candidate,
        "measurements": measurements,
        "corpus_sha256": manifest["files_sha256"],
        "normalization_sha256": digest(ROOT / "ml/text.py"),
        "script_sha256": digest(Path(__file__)),
        "encoder_files_sha256": {
            path.relative_to(encoder_path).as_posix(): digest(path)
            for path in sorted(encoder_path.rglob("*"))
            if path.is_file()
        },
        "limitations": [
            "45 formulations synthétiques d'apprentissage.",
            "Paramètres de rejet sélectionnés sur 23 exemples de développement.",
            "Les écarts de scores ne sont pas des probabilités de justesse.",
            "Aucun résultat de test final indépendant.",
            "Les propositions ML ne sont pas des catégories confirmées.",
            "Les preuves structurées restent gérées par log_decision.py.",
        ],
    }
    save_json(destination / "manifest.json", report)
    save_json(destination / "validation-predictions.json", predictions)
    (destination / "environment.txt").write_text(
        subprocess.check_output(
            [sys.executable, "-m", "pip", "freeze"], text=True
        ),
        encoding="utf-8",
    )

    proof = ROOT / "docs/ml/preuves/nlp"
    proof.mkdir(parents=True, exist_ok=True)
    save_json(proof / "v3-development-metrics.json", report)
    save_json(proof / "v3-development-predictions.json", predictions)

    print(f"\nModèle v3 conservé : {destination}")
    print("Politique candidate uniquement : aucun tag appliqué.")
    print("Modèles v1 et règles de décision conservés.")


if __name__ == "__main__":
    main()
