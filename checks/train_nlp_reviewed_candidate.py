"""Comparer une classification par sujet avec des résultats spécialisés."""

from collections import Counter
from datetime import datetime, timezone
from inspect import signature
import hashlib
import json
from pathlib import Path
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
CORPUS_VERSION = "nlp-reviewed-candidate-20261219T023404672631Z"


def read_jsonl(path):
    with path.open(encoding="utf-8") as source:
        return [json.loads(line) for line in source if line.strip()]


def save_json(path, value):
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_split(folder, split):
    events = read_jsonl(folder / f"{split}.jsonl")
    truth = read_jsonl(folder / f"{split}-truth.jsonl")
    if len(events) != len(truth):
        raise SystemExit(f"Corpus mal aligné : {folder}")
    for number, expected in enumerate(truth, start=1):
        if expected["source_line"] != number:
            raise SystemExit("Ordre des réponses incorrect.")
    return list(zip(events, truth))


def classifier():
    parameters = {
        "class_weight": "balanced",
        "max_iter": 5000,
        "random_state": 39,
    }
    if "alpha" in signature(LogisticRegression).parameters:
        parameters["alpha"] = 0.1
    else:
        parameters["C"] = 10.0
    return LogisticRegression(**parameters)


def main():
    if (ROOT / "docs/ml/preuves/nlp" / CORPUS_VERSION).exists():
        raise SystemExit("Preuves candidates déjà présentes : arrêt.")

    destination = BASE / "models" / CORPUS_VERSION
    if destination.exists():
        raise SystemExit("Modèle déjà présent : aucun remplacement.")

    taxonomy_manifest = json.loads(
        (BASE / "data" / CORPUS_VERSION / "manifest.json").read_text(encoding="utf-8")
    )
    taxonomy = taxonomy_manifest["categories"]
    category_for_pair = {
        (value["topic"], value["result"]): category
        for category, value in taxonomy.items()
    }

    validation_pairs = load_split(BASE / "data" / CORPUS_VERSION, "validation")
    validation_forms = {
        normalize_message(event["message"])
        for event, _ in validation_pairs
    }

    # Uniquement les ensembles d'apprentissage précédents.
    # Les réponses de validation n'entrent pas dans l'apprentissage.
    training = {}
    sources = {}
    excluded_overlap = 0

    for version in (CORPUS_VERSION,):
        folder = BASE / "data" / version
        pairs = load_split(folder, "train")
        for filename in ("train.jsonl", "train-truth.jsonl"):
            path = folder / filename
            sources[f"{version}/{filename}"] = digest(path)

        for event, expected in pairs:
            category = expected["category"]
            if category not in taxonomy:
                raise SystemExit(f"Catégorie inconnue : {category}")

            text = normalize_message(event["message"])
            if text in validation_forms:
                excluded_overlap += 1
                continue
            if text in training and training[text]["category"] != category:
                raise SystemExit("Étiquettes contradictoires après normalisation.")

            training[text] = {
                "category": category,
                **taxonomy[category],
            }

    texts = sorted(training)
    answers = [training[text] for text in texts]
    topic_labels = np.array([row["topic"] for row in answers])

    print("Formulations distinctes :", len(texts))
    print("Répartition par catégorie :")
    print(dict(Counter(row["category"] for row in answers)))
    print("Chevauchements de validation exclus :", excluded_overlap)

    encoder_path = BASE / "models/semantic-encoder-check"
    encoder = SentenceTransformer(str(encoder_path), device="cpu")

    train_vectors = encoder.encode(
        texts, normalize_embeddings=True, convert_to_numpy=True
    )
    validation_texts = [
        normalize_message(event["message"]) for event, _ in validation_pairs
    ]
    validation_vectors = encoder.encode(
        validation_texts,
        normalize_embeddings=True,
        convert_to_numpy=True,
    )

    vectorizer = TfidfVectorizer(
        strip_accents="unicode",
        ngram_range=(1, 2),
        sublinear_tf=True,
    )
    train_features = hstack([
        csr_matrix(train_vectors),
        vectorizer.fit_transform(texts),
    ], format="csr")
    validation_features = hstack([
        csr_matrix(validation_vectors),
        vectorizer.transform(validation_texts),
    ], format="csr")

    topic_model = classifier()
    topic_model.fit(train_features, topic_labels)

    outcome_models = {}
    for topic in sorted(set(topic_labels)):
        positions = np.flatnonzero(topic_labels == topic)
        labels = [answers[i]["result"] for i in positions]
        model = classifier()
        model.fit(train_features[positions], labels)
        outcome_models[topic] = model

    proposed_topics = topic_model.predict(validation_features)
    rows = []
    by_topic = {}

    for i, ((event, expected), topic) in enumerate(
        zip(validation_pairs, proposed_topics)
    ):
        outcome = outcome_models[topic].predict(
            validation_features[i:i + 1]
        )[0]
        category = category_for_pair[(topic, outcome)]

        # Diagnostic : résultat du spécialiste si le sujet était correct.
        # Le sujet attendu n'est jamais utilisé pour la prédiction principale.
        specialist_with_correct_topic = None
        if expected["known_type"]:
            specialist_with_correct_topic = str(
                outcome_models[expected["topic"]].predict(
                    validation_features[i:i + 1]
                )[0]
            )

            counts = by_topic.setdefault(
                expected["topic"],
                {"total": 0, "topic_correct": 0, "category_correct": 0,
                 "result_correct_with_expected_topic": 0},
            )
            counts["total"] += 1
            counts["topic_correct"] += int(topic == expected["topic"])
            counts["category_correct"] += int(category == expected["category"])
            counts["result_correct_with_expected_topic"] += int(
                specialist_with_correct_topic == expected["result"]
            )

        rows.append({
            "message": event["message"],
            "expected": expected,
            "proposed_topic": str(topic),
            "proposed_result": str(outcome),
            "proposed_category": category,
            "diagnostic_result_given_expected_topic": (
                specialist_with_correct_topic
            ),
        })

    print("\nValidation connue, par sujet :")
    for topic, counts in sorted(by_topic.items()):
        print(
            f"{topic} : sujet={counts['topic_correct']}/{counts['total']}, "
            f"catégorie={counts['category_correct']}/{counts['total']}, "
            f"résultat si sujet fourni="
            f"{counts['result_correct_with_expected_topic']}/{counts['total']}"
        )

    print("\nErreurs sur les connus :")
    for row in rows:
        expected = row["expected"]
        if expected["known_type"] and row["proposed_category"] != expected["category"]:
            print(
                f"{row['message']} | {expected['category']} "
                f"→ {row['proposed_category']}"
            )

    correct = sum(counts["category_correct"] for counts in by_topic.values())
    total = sum(counts["total"] for counts in by_topic.values())
    print(f"\nCatégories connues correctes : {correct}/{total}")
    print("Les inconnus reçoivent encore une proposition : rejet non activé.")

    destination.mkdir(parents=True, exist_ok=False)
    joblib.dump({
        "vectorizer": vectorizer,
        "topic_model": topic_model,
        "outcome_models": outcome_models,
        "category_for_pair": category_for_pair,
    }, destination / "classifier.joblib")

    report = {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "training_distinct_forms": len(texts),
        "training_sources_sha256": sources,
        "excluded_validation_overlap": excluded_overlap,
        "by_topic": by_topic,
        "known_correct": correct,
        "known_total": total,
        "normalization_sha256": digest(ROOT / "ml/text.py"),
        "script_sha256": digest(Path(__file__)),
        "limitations": [
            "Validation de développement déjà examinée.",
            "Corpus synthétique équilibré, pas de données réelles.",
            "Même architecture que la variante hiérarchique précédente ; corpus différent.",
            "Aucun rejet des inconnus validé par cette expérience.",
            "Les sorties restent des propositions ML.",
        ],
    }
    save_json(destination / "manifest.json", report)
    save_json(destination / "validation-predictions.json", rows)

    proof = ROOT / "docs/ml/preuves/nlp" / CORPUS_VERSION
    proof.mkdir(parents=True, exist_ok=False)
    save_json(proof / "balanced-development-metrics.json", report)
    save_json(proof / "balanced-development-predictions.json", rows)

    print(f"Modèle expérimental conservé : {destination}")
    print("Aucun ancien modèle remplacé. Aucun tag appliqué.")


if __name__ == "__main__":
    main()
