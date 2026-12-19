"""Comparer des politiques de rejet sur une validation de développement."""

from datetime import datetime, timezone
import json
from pathlib import Path
import sys

import joblib
import numpy as np
from sentence_transformers import SentenceTransformer

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ml.text import normalize_message  # noqa: E402 - import après préparation de sys.path


BASE = Path.home() / ".local/state/loganalyzer/ml"

# Exemples de développement : ils ne constituent pas un test final.
KNOWN = [
    ("auth_success", "La connexion de cet utilisateur a été autorisée"),
    ("auth_success", "Ouverture de session réussie"),
    ("auth_failure", "La connexion de cet utilisateur a été refusée"),
    ("auth_failure", "Authentification impossible avec ces identifiants"),
    ("notification_failure", "La notification n'est pas parvenue à son destinataire"),
    ("notification_failure", "Une erreur empêche l'envoi de la notification"),
    ("sql_slow", "Le traitement SQL list_tasks présente une lenteur"),
    ("sql_slow", "Temps d'exécution excessif pour la requête SQL"),
    ("report_ready", "Le rapport généré est maintenant disponible"),
    ("report_ready", "La préparation du rapport est terminée"),
    ("connector_retry", "Une tentative supplémentaire vers le connecteur est nécessaire"),
    ("connector_retry", "Recommencer la connexion au service externe"),
]

UNKNOWN = [
    ("backup_failure", "La sauvegarde nocturne a échoué"),
    ("backup_success", "La sauvegarde nocturne est terminée avec succès"),
    ("deployment_failure", "Le déploiement de la nouvelle version est bloqué"),
    ("deployment_success", "La nouvelle version a été déployée avec succès"),
    ("account_locked", "Le compte utilisateur est verrouillé par un administrateur"),
    ("session_expired", "La session utilisateur a expiré après inactivité"),
    ("notification_pending", "La notification attend encore son heure d'envoi"),
    ("sql_cancelled", "La requête SQL a été annulée avant son exécution"),
]


def save_json(path, value):
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def main():
    cases = [
        {"category": category, "message": message, "known": known}
        for known, examples in ((True, KNOWN), (False, UNKNOWN))
        for category, message in examples
    ]

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    folder = BASE / "reports" / f"nlp-rejection-development-{stamp}"
    folder.mkdir(parents=True, exist_ok=False)
    save_json(folder / "development-plan.json", cases)

    encoder = SentenceTransformer(
        str(BASE / "models/semantic-encoder-check"), device="cpu"
    )
    classifier = joblib.load(
        BASE / "models/nlp-classifier-v1/classifier.joblib"
    )
    references = np.load(
        BASE / "models/nlp-semantic-v1/reference-vectors.npy",
        allow_pickle=False,
    )
    vectors = encoder.encode(
        [normalize_message(case["message"]) for case in cases],
        normalize_embeddings=True,
        convert_to_numpy=True,
    )

    similarities = (vectors @ references.T).max(axis=1)
    probabilities = classifier.predict_proba(vectors)
    ordered = np.sort(probabilities, axis=1)
    margins = ordered[:, -1] - ordered[:, -2]
    predicted = classifier.classes_[np.argmax(probabilities, axis=1)]
    actual_known = np.array([case["known"] for case in cases])

    diagnostics = []
    for case, similarity, margin, category in zip(
        cases, similarities, margins, predicted
    ):
        diagnostics.append({
            **case,
            "predicted_category": str(category),
            "similarity": float(similarity),
            "classification_margin": float(margin),
        })
        print(
            f"{'CONNU' if case['known'] else 'INCONNU'} | "
            f"{case['category']} → {category} | "
            f"similarité={similarity:.3f}, écart={margin:.3f}"
        )

    measurements = []
    for similarity_threshold in (0.40, 0.50, 0.60, 0.70, 0.80):
        for margin_threshold in (0.00, 0.02, 0.05, 0.10, 0.20):
            accepted = (
                (similarities >= similarity_threshold)
                & (margins >= margin_threshold)
            )
            known_rejected = int(np.sum(actual_known & ~accepted))
            unknown_accepted = int(np.sum(~actual_known & accepted))
            known_correct = sum(
                bool(accepted[i]) and predicted[i] == case["category"]
                for i, case in enumerate(cases) if case["known"]
            )
            measurements.append({
                "similarity_threshold": similarity_threshold,
                "margin_threshold": margin_threshold,
                "known_correctly_classified_and_accepted": known_correct,
                "known_rejected": known_rejected,
                "unknown_accepted": unknown_accepted,
                "unknown_rejected": len(UNKNOWN) - unknown_accepted,
            })

    # Ordre d'affichage seulement : aucune politique n'est encore appliquée.
    ranked = sorted(
        measurements,
        key=lambda row: (
            row["unknown_accepted"] + row["known_rejected"],
            -row["known_correctly_classified_and_accepted"],
            row["unknown_accepted"],
        ),
    )

    print("\nCinq compromis à examiner :")
    for row in ranked[:5]:
        print(
            f"Similarité ≥ {row['similarity_threshold']:.2f}, "
            f"écart ≥ {row['margin_threshold']:.2f} : "
            f"{row['known_correctly_classified_and_accepted']}/{len(KNOWN)} "
            f"connus bien classés et acceptés ; "
            f"{row['known_rejected']} connus rejetés ; "
            f"{row['unknown_accepted']}/{len(UNKNOWN)} inconnus acceptés"
        )

    report = {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "purpose": "development_validation",
        "known_count": len(KNOWN),
        "unknown_count": len(UNKNOWN),
        "measurements": measurements,
        "policy_applied": False,
        "limitations": [
            "Petit ensemble synthétique.",
            "Les scores du classificateur ne sont pas calibrés.",
            "Un rejet signifie indéterminé, pas nouveauté démontrée.",
            "Une évaluation indépendante reste nécessaire.",
        ],
    }

    save_json(folder / "diagnostics.json", diagnostics)
    save_json(folder / "comparison.json", report)

    proof = ROOT / "docs/ml/preuves/nlp"
    proof.mkdir(parents=True, exist_ok=True)
    save_json(proof / "rejection-development-plan.json", cases)
    save_json(proof / "rejection-development-comparison.json", report)
    save_json(proof / "rejection-development-diagnostics.json", diagnostics)

    print(f"\nRapport : {folder}")
    print("Aucun modèle ni politique existante modifié.")


if __name__ == "__main__":
    main()
