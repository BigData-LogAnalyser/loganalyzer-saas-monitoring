"""Comparer classification initiale et contrôle d'authentification."""

from datetime import datetime, timezone
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ml.message_policy import decide_message  # noqa: E402 - import après préparation de sys.path


def main():
    proof = ROOT / "docs/ml/preuves/nlp"
    source = proof / "classifier-exploratory-predictions.json"
    rows = json.loads(source.read_text(encoding="utf-8"))

    results = []
    for row in rows:
        decision = decide_message(
            row["message"],
            row["classifier_category"],
            potentially_novel=row["potentially_novel"],
        )
        results.append({**row, "combined_decision": decision})

    metrics = {}
    for name, selected in (
        (
            "known_seen",
            [
                row for row in results
                if row["known_type"] and row["wording_seen_in_training"]
            ],
        ),
        (
            "known_unseen",
            [
                row for row in results
                if row["known_type"] and not row["wording_seen_in_training"]
            ],
        ),
    ):
        before = sum(
            row["proposed_tag"] == row["expected_category"]
            for row in selected
        )
        after = sum(
            row["combined_decision"]["category"] == row["expected_category"]
            for row in selected
        )
        abstentions = sum(
            row["combined_decision"]["category"] == "undetermined"
            for row in selected
        )
        corrected = sum(
            row["proposed_tag"] != row["expected_category"]
            and row["combined_decision"]["category"] == row["expected_category"]
            for row in selected
        )
        regressions = sum(
            row["proposed_tag"] == row["expected_category"]
            and row["combined_decision"]["category"] != row["expected_category"]
            for row in selected
        )
        metrics[name] = {
            "total": len(selected),
            "correct_before": before,
            "correct_after": after,
            "abstentions": abstentions,
            "corrected": corrected,
            "regressions": regressions,
        }

        print(f"\n{name}")
        print(f"Avant : {before}/{len(selected)} corrects")
        print(f"Après : {after}/{len(selected)} corrects")
        print(
            f"Corrections : {corrected}, régressions : {regressions}, "
            f"abstentions : {abstentions}"
        )

    novel = [row for row in results if not row["known_type"]]
    rejected = sum(
        row["combined_decision"]["category"] in {"unknown", "undetermined"}
        for row in novel
    )
    print(f"\nMessages nouveaux rejetés ou indéterminés : {rejected}/{len(novel)}")
    print("Cette règle ne constitue pas une correction du filtre de nouveauté.")

    changes = [
        row for row in results
        if row["combined_decision"]["category"] != row["proposed_tag"]
    ]
    print("\nDécisions modifiées :")
    for row in changes[:20]:
        print(
            f"{row['message']} | {row['proposed_tag']} → "
            f"{row['combined_decision']['category']}"
        )

    report = {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "known_messages": metrics,
        "new_messages": len(novel),
        "new_rejected_or_undetermined": rejected,
        "scope": "Diagnostic sur des résultats déjà examinés",
        "limitation": (
            "Les règles ont été développées après examen des erreurs. "
            "Un nouveau test indépendant est nécessaire."
        ),
    }

    for filename, value in (
        ("auth-policy-comparison.json", report),
        ("auth-policy-predictions.json", results),
    ):
        (proof / filename).write_text(
            json.dumps(value, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    print("\nComparaison conservée dans docs/ml/preuves/nlp.")
    print("Aucun modèle modifié et aucun tag indexé.")


if __name__ == "__main__":
    main()
