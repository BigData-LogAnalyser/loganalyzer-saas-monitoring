"""Évaluer le NLP sur le corpus de test, sans réapprentissage."""

from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys

import joblib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ml.entities import extract_entities  # noqa: E402 - import après préparation de sys.path
from ml.messages import assign_groups  # noqa: E402 - import après préparation de sys.path


BASE = Path.home() / ".local/state/loganalyzer/ml"


def read_jsonl(path):
    with path.open(encoding="utf-8") as source:
        return [json.loads(line) for line in source if line.strip()]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    model_folder = BASE / "models/nlp-groups-v1"
    model_path = model_folder / "groups.joblib"
    policy_path = model_folder / "frozen-policy.json"

    # Cette politique doit être conservée avant toute lecture du test.
    if not policy_path.exists():
        policy = {
            "version": "nlp-groups-v1",
            "distance_threshold": 0.30,
            "minimum_similarity": 0.65,
            "grouping_target": "message_template",
            "model_sha256": digest(model_path),
            "parameters_selected_using": "training_and_validation_only",
        }
        with policy_path.open("x", encoding="utf-8") as output:
            json.dump(policy, output, ensure_ascii=False, indent=2)
            output.write("\n")

    policy = json.loads(policy_path.read_text(encoding="utf-8"))
    if digest(model_path) != policy["model_sha256"]:
        raise SystemExit("Le modèle a changé depuis sa conservation.")

    model = joblib.load(model_path)
    if model["distance_threshold"] != policy["distance_threshold"]:
        raise SystemExit("Paramètres du modèle et de la politique différents.")

    corpus = BASE / "data/nlp-v1"
    events_path = corpus / "test.jsonl"
    truth_path = corpus / "test-truth.jsonl"
    events = read_jsonl(events_path)
    truth = read_jsonl(truth_path)

    if not events or len(events) != len(truth):
        raise SystemExit("Corpus de test vide ou réponses mal alignées.")

    # Le modèle reçoit uniquement les messages, jamais les réponses.
    predictions = assign_groups(
        model,
        [event["message"] for event in events],
        minimum_similarity=policy["minimum_similarity"],
    )

    sections = {
        "known_seen": Counter(),
        "known_unseen": Counter(),
        "new_type": Counter(),
    }
    entities = {
        field: Counter(correct=0, missed=0, extra=0)
        for field in ("ips", "emails", "usernames", "urls")
    }
    exact_messages = 0
    mistakes = []

    for number, (event, expected, predicted) in enumerate(
        zip(events, truth, predictions), start=1
    ):
        if expected["source_line"] != number:
            raise SystemExit("Ordre des réponses attendues incorrect.")

        known = expected["known_type"]
        if not known:
            section = "new_type"
        elif expected["wording_seen_in_training"]:
            section = "known_seen"
        else:
            section = "known_unseen"

        sections[section]["total"] += 1
        predicted_new = predicted["potentially_novel"]
        correct = predicted_new == (not known)
        sections[section]["correct"] += int(correct)
        sections[section]["incorrect"] += int(not correct)

        if not correct:
            mistakes.append({
                "source_line": number,
                "section": section,
                "message": event["message"],
                "expected_category": expected["category"],
                "predicted": predicted,
            })

        extracted = extract_entities(event["message"])
        entirely_correct = True

        for field, counts in entities.items():
            actual = set(extracted[field])
            wanted = set(expected["expected_entities"][field])
            counts["correct"] += len(actual & wanted)
            counts["missed"] += len(wanted - actual)
            counts["extra"] += len(actual - wanted)
            entirely_correct &= actual == wanted

        exact_messages += int(entirely_correct)

    true_new = sections["new_type"]["correct"]
    missed_new = sections["new_type"]["incorrect"]
    false_new = (
        sections["known_seen"]["incorrect"]
        + sections["known_unseen"]["incorrect"]
    )
    precision = (
        true_new / (true_new + false_new)
        if true_new + false_new else None
    )
    recall = (
        true_new / (true_new + missed_new)
        if true_new + missed_new else None
    )

    report = {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "test_sha256": digest(events_path),
        "truth_sha256": digest(truth_path),
        "policy": policy,
        "messages": len(events),
        "sections": {
            name: dict(counts) for name, counts in sections.items()
        },
        "novelty": {
            "correct": true_new,
            "missed": missed_new,
            "false_alerts": false_new,
            "precision": precision,
            "recall": recall,
        },
        "entities": {
            name: dict(counts) for name, counts in entities.items()
        },
        "messages_with_exact_entities": exact_messages,
    }

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    destination = BASE / "reports" / f"nlp-test-{stamp}"
    destination.mkdir(parents=True, exist_ok=False)

    for filename, value in (
        ("metrics.json", report),
        ("novelty-errors.json", mistakes),
        ("frozen-policy.json", policy),
    ):
        (destination / filename).write_text(
            json.dumps(value, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    labels = {
        "known_seen": "Formulations connues déjà apprises",
        "known_unseen": "Nouvelles formulations de types connus",
        "new_type": "Types réellement nouveaux",
    }

    lines = [
        "# SCRUM-39 — Test séparé de l'analyse des messages",
        "",
        "Évaluation sans réapprentissage ni modification des seuils.",
        "",
        "| Contrôle | Corrects | Total |",
        "|---|---:|---:|",
    ]
    for name, counts in sections.items():
        text = (
            f"{labels[name]} : "
            f"{counts['correct']}/{counts['total']} corrects"
        )
        print(text)
        lines.append(
            f"| {labels[name]} | {counts['correct']} "
            f"| {counts['total']} |"
        )

    print("\nExtraction des entités :")
    for field, counts in entities.items():
        print(
            f"{field} : {counts['correct']} correctes, "
            f"{counts['missed']} manquées, "
            f"{counts['extra']} ajoutées à tort"
        )

    precision_text = f"{precision:.1%}" if precision is not None else "N/D"
    recall_text = f"{recall:.1%}" if recall is not None else "N/D"
    print(f"\nPrécision de nouveauté : {precision_text}")
    print(f"Rappel de nouveauté : {recall_text}")
    print(f"Messages avec entités exactes : {exact_messages}/{len(events)}")

    proof = ROOT / "docs/ml/preuves/nlp"
    proof.mkdir(parents=True, exist_ok=True)
    (proof / "test-metrics.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    lines.extend([
        "",
        f"Précision de nouveauté : {precision_text}.",
        f"Rappel de nouveauté : {recall_text}.",
        "",
        f"Extraction entièrement correcte : {exact_messages}/{len(events)}.",
        "",
        "Ces mesures concernent un petit corpus synthétique.",
        "La reconnaissance comme type connu ne garantit pas",
        "l'attribution au bon groupe fonctionnel.",
        "L'extraction repose sur des règles, pas sur un modèle entraîné.",
        "",
        "[Métriques détaillées](preuves/nlp/test-metrics.json)",
        "",
        "Les erreurs détaillées sont conservées hors du dépôt",
        "dans le rapport local de cette exécution.",
    ])
    (ROOT / "docs/ml/test-nlp.md").write_text(
        "\n".join(lines) + "\n", encoding="utf-8"
    )

    print(f"\nRapport et erreurs détaillées : {destination}")
    print("Documentation : docs/ml/test-nlp.md")
    print("Modèle conservé sans modification.")


if __name__ == "__main__":
    main()
