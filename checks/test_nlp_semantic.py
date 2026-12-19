"""Tester la référence sémantique figée sur de nouvelles formulations."""

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys

import numpy as np
from sentence_transformers import SentenceTransformer

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ml.text import normalize_message  # noqa: E402 - import après préparation de sys.path


BASE = Path.home() / ".local/state/loganalyzer/ml"

# Catégorie attendue, message. Ces exemples ne servent pas aux réglages.
KNOWN = [
    ("auth_success", "Authentification validée pour utilisateur=alice"),
    ("auth_success", "L'utilisateur a réussi à se connecter"),
    ("auth_success", "Connexion autorisée, une session a été créée"),
    ("auth_failure", "Authentification rejetée pour utilisateur=bob"),
    ("auth_failure", "L'utilisateur ne parvient pas à ouvrir sa session"),
    ("auth_failure", "Accès interdit : identifiants de connexion incorrects"),
    ("notification_failure", "La notification destinée à client@example.org n'a pas pu être envoyée"),
    ("notification_failure", "Impossible de transmettre le message au destinataire"),
    ("notification_failure", "La livraison de la notification a échoué"),
    ("sql_slow", "L'exécution de list_tasks dans la base SQL prend trop de temps"),
    ("sql_slow", "La requête SQL list_tasks dépasse la durée habituelle"),
    ("sql_slow", "Lecture SQL list_tasks anormalement longue : 2800 ms"),
    ("report_ready", "Le rapport est prêt pour utilisateur=carol"),
    ("report_ready", "Le document de rapport a été généré et peut être téléchargé"),
    ("report_ready", "Création du rapport achevée, résultat disponible"),
    ("connector_retry", "Il faut retenter la connexion au connecteur distant"),
    ("connector_retry", "Une nouvelle connexion au service externe sera tentée"),
    ("connector_retry", "Réessayer de joindre le connecteur après cet échec"),
]

NOVEL = [
    ("report_failure", "La génération du rapport a échoué définitivement"),
    ("notification_success", "La notification a été livrée avec succès au destinataire"),
    ("sql_success", "La requête SQL list_tasks s'est terminée rapidement"),
    ("connector_disabled", "Le connecteur externe est désactivé définitivement"),
    ("memory_exhausted", "Allocation impossible : mémoire disponible épuisée"),
    ("data_corruption", "Le fichier importé est corrompu, contrôle d'intégrité invalide"),
]


def read_jsonl(path):
    with path.open(encoding="utf-8") as source:
        return [json.loads(line) for line in source if line.strip()]


def save_json(path, value):
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def main():
    folder = BASE / "models/nlp-semantic-v1"
    manifest = json.loads(
        (folder / "manifest.json").read_text(encoding="utf-8")
    )
    threshold = manifest["selected_policy"]["threshold"]
    references = json.loads(
        (folder / "references.json").read_text(encoding="utf-8")
    )
    vectors = np.load(folder / "reference-vectors.npy", allow_pickle=False)

    # La normalisation doit rester celle de la construction.
    current_hash = hashlib.sha256(
        (ROOT / "ml/text.py").read_bytes()
    ).hexdigest()
    if current_hash != manifest["normalization_sha256"]:
        raise SystemExit("Normalisation modifiée : arrêter avant le test.")

    # Les catégories servent uniquement à diagnostiquer les associations.
    corpus = BASE / "data/nlp-v1"
    train = read_jsonl(corpus / "train.jsonl")
    truth = read_jsonl(corpus / "train-truth.jsonl")
    if len(train) != len(truth):
        raise SystemExit("Réponses d'apprentissage mal alignées.")

    categories = {}
    for number, (event, expected) in enumerate(zip(train, truth), start=1):
        if expected["source_line"] != number:
            raise SystemExit("Ordre des réponses incorrect.")
        text = normalize_message(event["message"])
        categories.setdefault(text, set()).add(expected["category"])

    if any(len(categories.get(text, set())) != 1 for text in references):
        raise SystemExit("Catégories de référence absentes ou ambiguës.")

    cases = [
        {"category": category, "message": message, "known": known}
        for known, rows in ((True, KNOWN), (False, NOVEL))
        for category, message in rows
    ]

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    report_folder = BASE / "reports" / f"nlp-semantic-test-{stamp}"
    report_folder.mkdir(parents=True, exist_ok=False)
    save_json(report_folder / "test-plan.json", cases)

    encoder = SentenceTransformer(
        str(BASE / "models/semantic-encoder-check"), device="cpu"
    )
    embeddings = encoder.encode(
        [normalize_message(row["message"]) for row in cases],
        normalize_embeddings=True,
        convert_to_numpy=True,
    )
    similarities = embeddings @ vectors.T

    results = []
    correct_new = false_new = missed_new = known_correct = 0

    for case, row in zip(cases, similarities):
        nearest = int(np.argmax(row))
        score = float(row[nearest])
        predicted_new = score < threshold
        associated_category = next(iter(categories[references[nearest]]))

        correct_new += int(not case["known"] and predicted_new)
        false_new += int(case["known"] and predicted_new)
        missed_new += int(not case["known"] and not predicted_new)
        known_correct += int(
            case["known"]
            and not predicted_new
            and associated_category == case["category"]
        )

        result = {
            **case,
            "similarity": score,
            "predicted_new": predicted_new,
            "nearest_reference": references[nearest],
            "associated_category": associated_category,
        }
        results.append(result)
        print(
            f"{case['category']} | similarité={score:.3f} | "
            f"{'NOUVEAU' if predicted_new else associated_category}"
        )

    precision = (
        correct_new / (correct_new + false_new)
        if correct_new + false_new else None
    )
    recall = correct_new / len(NOVEL)

    metrics = {
        "threshold": threshold,
        "known_messages": len(KNOWN),
        "known_falsely_flagged_new": false_new,
        "known_correctly_associated": known_correct,
        "new_messages": len(NOVEL),
        "new_correctly_detected": correct_new,
        "new_missed": missed_new,
        "novelty_precision": precision,
        "novelty_recall": recall,
        "scope": "Petit test synthétique de reformulation et de sens opposés",
    }
    save_json(report_folder / "metrics.json", metrics)
    save_json(report_folder / "predictions.json", results)

    proof = ROOT / "docs/ml/preuves/nlp"
    proof.mkdir(parents=True, exist_ok=True)
    for name, value in (
        ("semantic-test-plan.json", cases),
        ("semantic-test-metrics.json", metrics),
        ("semantic-test-predictions.json", results),
    ):
        save_json(proof / name, value)

    precision_text = f"{precision:.1%}" if precision is not None else "N/D"
    print(f"\nSeuil conservé : {threshold}")
    print(f"Messages connus signalés à tort : {false_new}/{len(KNOWN)}")
    print(f"Messages connus associés au bon type : {known_correct}/{len(KNOWN)}")
    print(f"Vrais nouveaux repérés : {correct_new}/{len(NOVEL)}")
    print(f"Nouveaux manqués : {missed_new}")
    print(f"Précision de nouveauté : {precision_text}")
    print(f"Rappel de nouveauté : {recall:.1%}")
    print(f"Rapport : {report_folder}")
    print("Aucun seuil ni modèle modifié.")


if __name__ == "__main__":
    main()
