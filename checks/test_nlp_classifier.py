"""Évaluer le classificateur figé, sans réapprentissage."""

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys

import joblib
import numpy as np
from sentence_transformers import SentenceTransformer
from sklearn.metrics import classification_report, confusion_matrix

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ml.text import normalize_message  # noqa: E402 - import après préparation de sys.path


BASE = Path.home() / ".local/state/loganalyzer/ml"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_jsonl(path):
    with path.open(encoding="utf-8") as source:
        return [json.loads(line) for line in source if line.strip()]


def save_json(path, value):
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def main():
    folder = BASE / "models/nlp-classifier-v1"
    manifest = json.loads(
        (folder / "manifest.json").read_text(encoding="utf-8")
    )
    if digest(ROOT / "ml/text.py") != manifest["normalization_sha256"]:
        raise SystemExit("Normalisation modifiée : arrêt.")

    encoder_path = BASE / "models/semantic-encoder-check"
    for relative, expected in manifest["encoder_files_sha256"].items():
        if digest(encoder_path / relative) != expected:
            raise SystemExit("Modèle sémantique modifié : arrêt.")

    corpus = BASE / "data/nlp-v1"
    events = read_jsonl(corpus / "test.jsonl")
    truth = read_jsonl(corpus / "test-truth.jsonl")
    if not events or len(events) != len(truth):
        raise SystemExit("Corpus vide ou mal aligné.")
    for number, row in enumerate(truth, start=1):
        if row["source_line"] != number:
            raise SystemExit("Ordre des réponses incorrect.")

    classifier_path = folder / "classifier.joblib"
    classifier = joblib.load(classifier_path)
    encoder = SentenceTransformer(str(encoder_path), device="cpu")
    vectors = encoder.encode(
        [normalize_message(event["message"]) for event in events],
        normalize_embeddings=True,
        convert_to_numpy=True,
    )
    predicted = classifier.predict(vectors)
    classes = list(classifier.classes_)

    sections = {}
    for name, positions in (
        (
            "known_seen",
            [
                i for i, row in enumerate(truth)
                if row["known_type"] and row["wording_seen_in_training"]
            ],
        ),
        (
            "known_unseen",
            [
                i for i, row in enumerate(truth)
                if row["known_type"] and not row["wording_seen_in_training"]
            ],
        ),
    ):
        actual = [truth[i]["category"] for i in positions]
        guessed = [predicted[i] for i in positions]
        correct = sum(a == b for a, b in zip(actual, guessed))
        sections[name] = {
            "correct": correct,
            "total": len(positions),
            "metrics": classification_report(
                actual, guessed, labels=classes,
                output_dict=True, zero_division=0,
            ),
            "confusion_matrix": confusion_matrix(
                actual, guessed, labels=classes
            ).tolist(),
        }
        print(f"\n{name} : {correct}/{len(positions)} corrects")
        print(classification_report(
            actual, guessed, labels=classes,
            digits=3, zero_division=0,
        ))

    # Évaluer aussi la politique de nouveauté existante, sans réglage.
    semantic_folder = BASE / "models/nlp-semantic-v1"
    semantic_manifest = json.loads(
        (semantic_folder / "manifest.json").read_text(encoding="utf-8")
    )
    if (
        semantic_manifest["normalization_sha256"]
        != manifest["normalization_sha256"]
        or semantic_manifest["encoder_files_sha256"]
        != manifest["encoder_files_sha256"]
    ):
        raise SystemExit("Références sémantiques incompatibles.")

    threshold = semantic_manifest["selected_policy"]["threshold"]
    reference_vectors = np.load(
        semantic_folder / "reference-vectors.npy", allow_pickle=False
    )
    similarity = (vectors @ reference_vectors.T).max(axis=1)
    new_flags = similarity < threshold

    rows = []
    for number, (event, expected, category, score, is_new) in enumerate(
        zip(events, truth, predicted, similarity, new_flags), start=1
    ):
        rows.append({
            "source_line": number,
            "message": event["message"],
            "expected_category": expected["category"],
            "known_type": expected["known_type"],
            "wording_seen_in_training": expected["wording_seen_in_training"],
            "classifier_category": str(category),
            "similarity": float(score),
            "potentially_novel": bool(is_new),
            "proposed_tag": "unknown" if is_new else str(category),
        })

    known_rows = [row for row in rows if row["known_type"]]
    novel_rows = [row for row in rows if not row["known_type"]]
    correct_tags = sum(
        row["proposed_tag"] == row["expected_category"]
        for row in known_rows
    )
    rejected_known = sum(row["potentially_novel"] for row in known_rows)
    detected_new = sum(row["potentially_novel"] for row in novel_rows)
    missed_new = len(novel_rows) - detected_new

    print("\nPolitique combinée, seuil conservé :", threshold)
    print(f"Messages connus correctement tagués : {correct_tags}/{len(known_rows)}")
    print(f"Messages connus rejetés comme nouveaux : {rejected_known}")
    print(f"Types nouveaux rejetés : {detected_new}/{len(novel_rows)}")
    print(f"Messages nouveaux acceptés à tort : {missed_new}")

    report = {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "classes": classes,
        "classifier_sha256": digest(classifier_path),
        "test_sha256": digest(corpus / "test.jsonl"),
        "truth_sha256": digest(corpus / "test-truth.jsonl"),
        "sections": sections,
        "combined_policy": {
            "novelty_threshold": threshold,
            "known_correctly_tagged": correct_tags,
            "known_total": len(known_rows),
            "known_rejected_as_new": rejected_known,
            "new_detected": detected_new,
            "new_total": len(novel_rows),
            "new_missed": missed_new,
        },
        "limitation": (
            "Corpus déjà examiné lors du développement NLP : "
            "évaluation exploratoire de cette nouvelle classification, "
            "pas une validation finale indépendante."
        ),
    }

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    destination = BASE / "reports" / f"nlp-classifier-test-{stamp}"
    destination.mkdir(parents=True, exist_ok=False)
    save_json(destination / "metrics.json", report)
    save_json(destination / "predictions.json", rows)

    proof = ROOT / "docs/ml/preuves/nlp"
    proof.mkdir(parents=True, exist_ok=True)
    save_json(proof / "classifier-exploratory-metrics.json", report)
    save_json(proof / "classifier-exploratory-predictions.json", rows)

    print(f"\nRapport : {destination}")
    print("Aucun modèle ni seuil modifié. Aucun tag indexé.")


if __name__ == "__main__":
    main()
