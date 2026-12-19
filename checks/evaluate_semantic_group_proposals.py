"""Évaluer les propositions de rapprochement sur des exemples de développement."""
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


CASES = [
    ("Connexion autorisée", "Authentification réussie", True),
    ("Connexion refusée", "Authentification échouée", True),
    (
        "Connexion refusée pour utilisateur=alice",
        "Connexion refusée pour utilisateur=bob", True,
    ),
    ("Le rapport est disponible", "Le document du rapport est prêt", True),
    ("La requête SQL est lente", "La lecture en base prend trop de temps", True),
    ("Connexion autorisée", "Connexion refusée", False),
    ("Authentification réussie", "Authentification échouée", False),
    ("La requête SQL est lente", "La requête SQL se termine rapidement", False),
    ("Le rapport est prêt", "La génération du rapport a échoué", False),
    ("Connexion autorisée", "La requête SQL est lente", False),
]


def document(message):
    return {
        "message": message,
        "service": {"name": "semantic-development"},
        "event": {"dataset": "saas.application"},
    }


def main():
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    folder = ROOT / "docs/ml/preuves/nlp" / ("semantic-group-development-" + stamp)
    folder.mkdir(parents=True, exist_ok=False)

    plan = {
        "purpose": "Développement uniquement ; aucun test final indépendant",
        "threshold": 0.70,
        "automatic_merge": False,
        "cases": [
            {"first": first, "second": second, "equivalent": expected}
            for first, second, expected in CASES
        ],
    }
    (folder / "plan.json").write_text(
        json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    encoder_path = (
        Path.home() / ".local/state/loganalyzer/ml/models/semantic-encoder-check"
    )
    encoder = SentenceTransformer(str(encoder_path), device="cpu")
    texts = [
        normalize_message(message)
        for first, second, _ in CASES
        for message in (first, second)
    ]
    vectors = encoder.encode(
        texts, normalize_embeddings=True, convert_to_numpy=True
    )

    predictions = []
    counts = {
        "correct_proposals": 0,
        "incorrect_proposals": 0,
        "equivalent_pairs_not_proposed": 0,
        "different_pairs_not_proposed": 0,
        "review_required": 0,
    }

    for number, (first, second, equivalent) in enumerate(CASES):
        similarity = max(0.0, min(1.0, float(
            vectors[number * 2] @ vectors[number * 2 + 1]
        )))
        result = assess_pair(document(first), document(second), similarity)
        proposed = result["status"] in {"suggested", "same_template"}

        if proposed:
            key = "correct_proposals" if equivalent else "incorrect_proposals"
        else:
            key = (
                "equivalent_pairs_not_proposed"
                if equivalent else "different_pairs_not_proposed"
            )
        counts[key] += 1
        counts["review_required"] += result["status"] == "review_required"

        predictions.append({
            "first": first, "second": second,
            "expected_equivalent": equivalent,
            "similarity": similarity, **result,
        })
        print(
            f"{result['status']} | proximité={similarity:.3f} | "
            f"{first} / {second}"
        )

    report = {
        "scope": "10 paires synthétiques de développement",
        "threshold": 0.70,
        "counts": counts,
        "limitations": [
            "Petit corpus connu des développeurs.",
            "Aucune conclusion générale sur la qualité du regroupement.",
            "Les règles de confirmation couvrent surtout l’authentification.",
            "Les cas à vérifier ne sont pas des regroupements réussis.",
        ],
    }
    for filename, value in (
        ("predictions.json", predictions), ("metrics.json", report),
    ):
        (folder / filename).write_text(
            json.dumps(value, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    print("\nBILAN :", json.dumps(counts, ensure_ascii=False))
    print("Rapports :", folder)
    print("Aucun entraînement, aucune fusion ni modification des logs.")


if __name__ == "__main__":
    main()
