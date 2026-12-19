"""Comparer des seuils de développement sans modifier le candidat actif."""
from datetime import datetime, timezone
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from ml.group_compatibility import assess_pair  # noqa: E402


def document(message):
    return {
        "message": message,
        "service": {"name": "semantic-development"},
        "event": {"dataset": "saas.application"},
    }


def main():
    source = (
        ROOT / "docs/ml/preuves/nlp"
        / "semantic-group-development-20261219T020458532520Z"
        / "predictions.json"
    )
    rows = json.loads(source.read_text(encoding="utf-8"))
    thresholds = [0.20, 0.25, 0.30, 0.40, 0.50, 0.60, 0.70, 0.80]
    comparisons = []

    for threshold in thresholds:
        counts = {
            "correct_proposals": 0,
            "incorrect_proposals": 0,
            "equivalent_pairs_not_proposed": 0,
        }
        for row in rows:
            result = assess_pair(
                document(row["first"]),
                document(row["second"]),
                row["similarity"],
                minimum_similarity=threshold,
            )
            proposed = result["status"] in {"suggested", "same_template"}
            if proposed:
                key = (
                    "correct_proposals" if row["expected_equivalent"]
                    else "incorrect_proposals"
                )
                counts[key] += 1
            elif row["expected_equivalent"]:
                counts["equivalent_pairs_not_proposed"] += 1

        comparisons.append({"threshold": threshold, **counts})
        print(
            f"Seuil {threshold:.2f} : "
            f"{counts['correct_proposals']} bonnes propositions ; "
            f"{counts['incorrect_proposals']} mauvaises ; "
            f"{counts['equivalent_pairs_not_proposed']} équivalences non proposées"
        )

    report = {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "source": str(source.relative_to(ROOT)),
        "purpose": "Comparaison de développement sur des exemples déjà examinés",
        "comparisons": comparisons,
        "active_policy_changed": False,
        "limitation": "Un seuil choisi ici devra être vérifié sur d’autres exemples.",
    }
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    output = ROOT / "docs/ml/preuves/nlp" / (
        "semantic-group-threshold-comparison-" + stamp + ".json"
    )
    output.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print("Rapport :", output)
    print("Aucun modèle, groupe enregistré ou seuil actif modifié.")


if __name__ == "__main__":
    main()
