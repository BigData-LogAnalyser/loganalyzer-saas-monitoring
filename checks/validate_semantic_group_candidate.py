"""Vérifier le candidat 0,25 sur d’autres exemples de développement."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys

os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["TRANSFORMERS_OFFLINE"] = "1"

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from ml.group_compatibility import assess_pair  # noqa: E402
from ml.text import normalize_message  # noqa: E402
from sentence_transformers import SentenceTransformer  # noqa: E402


THRESHOLD = 0.25
CASES = [
    ("Accès à la session accordé", "Connexion utilisateur acceptée", True),
    ("Connexion utilisateur refusée", "Échec de connexion utilisateur", True),
    (
        "Connexion autorisée pour utilisateur=carol depuis 192.0.2.5",
        "Connexion autorisée pour utilisateur=david depuis 192.0.2.8",
        True,
    ),
    ("Le rapport peut être téléchargé", "Le rapport est disponible au téléchargement", True),
    ("La requête SQL dépasse le temps habituel", "Exécution SQL anormalement longue", True),
    ("La notification n’a pas été envoyée", "Échec de livraison de la notification", True),
    ("Connexion utilisateur acceptée", "Connexion utilisateur rejetée", False),
    ("Session ouverte avec succès", "Impossible d’ouvrir la session", False),
    ("Notification envoyée avec succès", "Notification non envoyée", False),
    ("Requête SQL exécutée rapidement", "Requête SQL anormalement lente", False),
    ("Rapport généré", "Rapport supprimé", False),
    (
        "Connexion autorisée pour consulter un rapport",
        "Connexion autorisée pour supprimer un compte",
        False,
    ),
]


def document(message):
    return {
        "message": message,
        "service": {"name": "semantic-development"},
        "event": {"dataset": "saas.application"},
    }


def main():
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    folder = ROOT / "docs/ml/preuves/nlp" / ("semantic-candidate-validation-" + stamp)
    folder.mkdir(parents=True, exist_ok=False)
    (folder / "plan.json").write_text(json.dumps({
        "threshold": THRESHOLD,
        "scope": "Nouvelle validation de développement ; aucun test final",
        "cases": CASES,
    }, ensure_ascii=False, indent=2), encoding="utf-8")

    encoder = SentenceTransformer(
        str(Path.home() / ".local/state/loganalyzer/ml/models/semantic-encoder-check"),
        device="cpu",
    )
    vectors = encoder.encode(
        [normalize_message(text) for first, second, _ in CASES for text in (first, second)],
        normalize_embeddings=True,
        convert_to_numpy=True,
    )
    counts = {
        "correct_proposals": 0,
        "incorrect_proposals": 0,
        "equivalent_pairs_not_proposed": 0,
        "different_pairs_not_proposed": 0,
    }
    predictions = []

    for index, (first, second, expected) in enumerate(CASES):
        similarity = max(0.0, min(1.0, float(
            vectors[index * 2] @ vectors[index * 2 + 1]
        )))
        result = assess_pair(
            document(first), document(second), similarity,
            minimum_similarity=THRESHOLD,
        )
        proposed = result["status"] in {"suggested", "same_template"}
        if proposed:
            key = "correct_proposals" if expected else "incorrect_proposals"
        else:
            key = (
                "equivalent_pairs_not_proposed" if expected
                else "different_pairs_not_proposed"
            )
        counts[key] += 1
        predictions.append({
            "first": first, "second": second,
            "expected_equivalent": expected,
            "similarity": similarity, **result,
        })
        print(
            f"{result['status']} | proximité={similarity:.3f} | "
            f"{first} / {second}"
        )

    for filename, value in (
        ("metrics.json", {"threshold": THRESHOLD, "counts": counts}),
        ("predictions.json", predictions),
    ):
        (folder / filename).write_text(
            json.dumps(value, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    print("\nBILAN :", json.dumps(counts, ensure_ascii=False))
    print("Rapports :", folder)
    print("Aucun seuil actif modifié ; aucune fusion des logs.")


if __name__ == "__main__":
    main()
