"""Construire une référence sémantique et évaluer sa nouveauté."""

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import subprocess
import sys

import numpy as np
from sentence_transformers import SentenceTransformer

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


def main():
    destination = BASE / "models/nlp-semantic-v1"
    encoder_path = BASE / "models/semantic-encoder-check"
    corpus = BASE / "data/nlp-v1"

    if destination.exists():
        raise SystemExit("Résultats déjà présents : aucun remplacement.")
    if not (encoder_path / "modules.json").exists():
        raise SystemExit("Copie locale du modèle absente ou incomplète.")

    train_path = corpus / "train.jsonl"
    validation_path = corpus / "validation.jsonl"
    truth_path = corpus / "validation-truth.jsonl"

    train = read_jsonl(train_path)
    validation = read_jsonl(validation_path)
    if not train or not validation:
        raise SystemExit("Corpus vide.")

    references = sorted({
        normalize_message(event["message"]) for event in train
    })
    messages = [
        normalize_message(event["message"]) for event in validation
    ]
    if any(not text for text in references + messages):
        raise SystemExit("Message normalisé vide.")

    print("Chargement du modèle local sur CPU…")
    encoder = SentenceTransformer(str(encoder_path), device="cpu")
    reference_vectors = encoder.encode(
        references,
        normalize_embeddings=True,
        convert_to_numpy=True,
        show_progress_bar=True,
    )
    validation_vectors = encoder.encode(
        messages,
        normalize_embeddings=True,
        convert_to_numpy=True,
        show_progress_bar=True,
    )

    similarities = validation_vectors @ reference_vectors.T
    nearest = np.argmax(similarities, axis=1)
    scores = similarities[np.arange(len(messages)), nearest]

    # Les corrections ne participent pas à la représentation des messages.
    truth = read_jsonl(truth_path)
    if len(truth) != len(messages):
        raise SystemExit("Réponses de validation mal alignées.")
    for number, expected in enumerate(truth, start=1):
        if expected["source_line"] != number:
            raise SystemExit("Ordre des réponses incorrect.")

    actually_new = np.array([
        not expected["known_type"] for expected in truth
    ])

    measurements = []
    for threshold in (0.40, 0.50, 0.60, 0.65, 0.70, 0.75, 0.80, 0.85, 0.90):
        predicted_new = scores < threshold
        correct = int(np.sum(predicted_new & actually_new))
        false_alerts = int(np.sum(predicted_new & ~actually_new))
        missed = int(np.sum(~predicted_new & actually_new))

        precision = (
            correct / (correct + false_alerts)
            if correct + false_alerts else 0.0
        )
        recall = (
            correct / (correct + missed)
            if correct + missed else 0.0
        )
        f1 = (
            2 * precision * recall / (precision + recall)
            if precision + recall else 0.0
        )
        measurements.append({
            "threshold": threshold,
            "correct_new": correct,
            "false_alerts": false_alerts,
            "missed_new": missed,
            "precision": precision,
            "recall": recall,
            "f1": f1,
        })
        print(
            f"Seuil {threshold:.2f} : {correct} nouveaux repérés, "
            f"{false_alerts} fausses alertes, {missed} manqués ; "
            f"précision={precision:.1%}, rappel={recall:.1%}"
        )

    best = max(
        measurements,
        key=lambda row: (
            row["f1"], -row["false_alerts"], -row["threshold"]
        ),
    )
    predictions = [
        {
            "source_line": number,
            "nearest_reference_id": int(reference),
            "similarity": float(score),
            "potentially_novel": bool(score < best["threshold"]),
        }
        for number, (reference, score) in enumerate(
            zip(nearest, scores), start=1
        )
    ]

    encoder_files = {
        path.relative_to(encoder_path).as_posix(): digest(path)
        for path in sorted(encoder_path.rglob("*"))
        if path.is_file()
    }
    report = {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "pretrained_model": (
            "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
        ),
        "encoder_fine_tuned": False,
        "encoder_files_sha256": encoder_files,
        "training_sha256": digest(train_path),
        "validation_sha256": digest(validation_path),
        "truth_sha256": digest(truth_path),
        "normalization_sha256": digest(ROOT / "ml/text.py"),
        "script_sha256": digest(Path(__file__)),
        "reference_count": len(references),
        "selection_data": "validation",
        "selected_policy": best,
        "all_thresholds": measurements,
        "limitation": (
            "Cette validation ne mesure pas la reconnaissance "
            "des reformulations inédites de types connus."
        ),
    }

    destination.mkdir(parents=True, exist_ok=False)
    np.save(destination / "reference-vectors.npy", reference_vectors)
    save_json(destination / "references.json", references)
    save_json(destination / "manifest.json", report)
    save_json(
        destination / "validation-predictions.json", predictions
    )

    dependencies = subprocess.check_output(
        [sys.executable, "-m", "pip", "freeze"], text=True
    )
    (destination / "environment.txt").write_text(
        dependencies, encoding="utf-8"
    )

    proof = ROOT / "docs/ml/preuves/nlp"
    proof.mkdir(parents=True, exist_ok=True)
    save_json(proof / "semantic-validation.json", report)

    lines = [
        "# SCRUM-39 — Validation de la référence sémantique",
        "",
        "Modèle multilingue préentraîné, exécuté localement sur CPU.",
        "Ses poids ne sont pas réentraînés.",
        "Les formulations normalisées d'apprentissage servent de référence.",
        "",
        f"Références : {len(references)}.",
        f"Seuil sélectionné sur validation : {best['threshold']}.",
        "",
        "Un message est potentiellement nouveau si sa similarité",
        "avec toutes les références est inférieure au seuil.",
        "La similarité n'est pas une probabilité.",
        "",
        report["limitation"],
        "Un nouveau test indépendant reste nécessaire.",
        "Le test TF-IDF déjà examiné reste un résultat exploratoire",
        "pour les améliorations décidées après son examen.",
        "",
        "Cette analyse ne valide pas encore le regroupement fonctionnel",
        "ni la classification automatique des logs.",
        "",
        "[Métriques de validation](preuves/nlp/semantic-validation.json)",
    ]
    (ROOT / "docs/ml/nlp-semantique.md").write_text(
        "\n".join(lines) + "\n", encoding="utf-8"
    )

    print(f"\nRéférences construites : {len(references)}")
    print(f"Seuil retenu : {best['threshold']}")
    print(f"Résultats : {destination}")
    print("Documentation : docs/ml/nlp-semantique.md")
    print("Aucun corpus de test utilisé pendant cette exécution.")


if __name__ == "__main__":
    main()
