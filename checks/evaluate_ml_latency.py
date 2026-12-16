"""Évaluer les ralentissements HTTP et SQL sur la validation."""

from datetime import datetime, timezone
import json
from pathlib import Path


BASE = Path.home() / ".local/state/loganalyzer/ml"
REPORT = BASE / "reports/latency-validation-20261216T130217913140Z"
STEP = 300_000


def ms(value):
    return int(
        datetime.fromisoformat(
            value.replace("Z", "+00:00")
        ).timestamp() * 1000
    )


def main():
    plan = json.loads(
        (BASE / "data/validation-v1/validation-truth.json").read_text(
            encoding="utf-8"
        )
    )

    available = {"http": set(), "sql": set()}
    source = BASE / "data/validation-v1/validation.jsonl"
    with source.open(encoding="utf-8") as events:
        for line in events:
            event = json.loads(line)
            family = event["event_type"]
            if family in available:
                bucket = ms(event["timestamp"]) // STEP * STEP
                available[family].add((event["service"], bucket))

    measurements = []
    for name, family, incident_kind in (
        ("http-latency", "http", "http_latency"),
        ("sql-latency", "sql", "sql_latency"),
    ):
        incident = next(
            row for row in plan["incidents"]
            if row["kind"] == incident_kind
        )
        planned = {
            (incident["service"], bucket)
            for bucket in range(
                ms(incident["start"]), ms(incident["end"]), STEP
            )
        }
        expected = planned & available[family]
        without_data = planned - available[family]

        records = json.loads(
            (REPORT / f"{name}-records.json").read_text(
                encoding="utf-8"
            )
        )
        selected = [
            record for record in records
            if record["record_score"] >= 25
        ]
        detected = {
            (record["partition_field_value"], record["timestamp"])
            for record in selected
        }
        correct = len(detected & expected)
        missed = len(expected - detected)
        outside = len(detected - planned)
        precision = correct / len(detected) if detected else None
        recall = correct / len(expected) if expected else None

        matched_records = [
            record for record in selected
            if (
                record["partition_field_value"], record["timestamp"]
            ) in expected
        ]
        first_timestamp = min(
            (record["timestamp"] for record in matched_records),
            default=None,
        )
        delay = (
            (first_timestamp - ms(incident["start"])) / 60000
            if first_timestamp is not None else None
        )

        row = {
            "analysis": name,
            "threshold": 25,
            "policy": "score seul",
            "planned_intervals": len(planned),
            "intervals_with_data": len(expected),
            "intervals_without_data": len(without_data),
            "correct": correct,
            "missed_with_data": missed,
            "outside_incidents": outside,
            "precision": precision,
            "recall_on_observable_intervals": recall,
            "incident_detected": bool(matched_records),
            "first_flag_bucket_delay_minutes": delay,
        }
        measurements.append(row)

        precision_text = (
            f"{precision:.1%}" if precision is not None else "N/D"
        )
        recall_text = f"{recall:.1%}" if recall is not None else "N/D"
        print(f"\n{name} — score seul, seuil 25")
        print(
            f"{len(planned)} intervalles prévus, "
            f"{len(expected)} avec données, "
            f"{len(without_data)} sans données"
        )
        print(
            f"{correct} corrects, {missed} manqués avec données, "
            f"{outside} hors incident"
        )
        print(f"Précision={precision_text}, rappel={recall_text}")
        print(
            "Incident repéré : "
            + ("OUI" if matched_records else "NON")
        )
        print(f"Décalage du premier intervalle signalé : {delay} min")

    (REPORT / "metrics.json").write_text(
        json.dumps(measurements, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    lines = [
        "# SCRUM-39 — Première validation des lenteurs",
        "",
        "Deux analyses high_mean sur event.duration, par service,",
        "avec des intervalles de 5 minutes.",
        "Les analyses HTTP et SQL utilisent des données séparées.",
        "",
        "Apprentissage : du 1 au 15 novembre 2026, fin exclue.",
        "Validation : du 15 au 22 novembre 2026, fin exclue.",
        "Toutes les dates sont en UTC.",
        "",
        "| Analyse | Avec données | Corrects | Manqués | Hors incident |",
        "|---|---:|---:|---:|---:|",
    ]
    for row in measurements:
        lines.append(
            f"| {row['analysis']} | {row['intervals_with_data']} | "
            f"{row['correct']} | {row['missed_with_data']} | "
            f"{row['outside_incidents']} |"
        )

    lines.extend([
        "",
        "Le seuil de 25 est évalué sur les résultats bruts.",
        "Le filtre du volume n'est pas appliqué automatiquement aux lenteurs.",
        "Les intervalles sans donnée sont comptés séparément.",
        "Le rappel concerne uniquement les intervalles avec données.",
        "",
        "Le décalage jusqu'au premier intervalle signalé ne mesure pas",
        "le délai réel d'une notification.",
        "Le modèle continue à s'adapter pendant l'analyse.",
        "",
        "Les requêtes lentes isolées peuvent être masquées par une moyenne.",
        "Ces analyses ne constituent donc pas une validation complète",
        "de la détection de valeurs aberrantes individuelles.",
        "",
        "L'évaluation sur un nouveau corpus de test reste à réaliser.",
        f"Rapports locaux : {REPORT}",
    ])
    Path("docs/ml/validation-lenteurs.md").write_text(
        "\n".join(lines) + "\n", encoding="utf-8"
    )
    print("\nMétriques et documentation enregistrées.")


if __name__ == "__main__":
    main()
