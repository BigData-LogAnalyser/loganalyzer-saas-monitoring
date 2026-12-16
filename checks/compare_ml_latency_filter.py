"""Évaluer un filtre de hausse courante pour les lenteurs."""

from datetime import datetime, timezone
import json
import math

from evaluate_ml_latency import BASE, REPORT, STEP, ms


def above_upper_bound(record):
    explanation = record.get("anomaly_score_explanation") or {}
    actual = record.get("actual")
    upper = explanation.get("upper_confidence_bound")

    if not isinstance(actual, list) or len(actual) != 1:
        return None
    if not all(
        type(value) in (int, float) and math.isfinite(value)
        for value in (actual[0], upper)
    ):
        return None

    return actual[0] > upper


def main():
    plan = json.loads(
        (BASE / "data/validation-v1/validation-truth.json").read_text(
            encoding="utf-8"
        )
    )
    available = {"http": set(), "sql": set()}
    with (
        BASE / "data/validation-v1/validation.jsonl"
    ).open(encoding="utf-8") as source:
        for line in source:
            event = json.loads(line)
            family = event["event_type"]
            if family in available:
                bucket = ms(event["timestamp"]) // STEP * STEP
                available[family].add((event["service"], bucket))

    measurements = []
    remaining = []

    for name, family, kind in (
        ("http-latency", "http", "http_latency"),
        ("sql-latency", "sql", "sql_latency"),
    ):
        incident = next(
            row for row in plan["incidents"] if row["kind"] == kind
        )
        planned = {
            (incident["service"], bucket)
            for bucket in range(
                ms(incident["start"]), ms(incident["end"]), STEP
            )
        }
        expected = planned & available[family]
        records = json.loads(
            (REPORT / f"{name}-records.json").read_text(encoding="utf-8")
        )
        candidates = [
            record for record in records if record["record_score"] >= 25
        ]

        for filtered in (False, True):
            selected = [
                record for record in candidates
                if not filtered or above_upper_bound(record) is not False
            ]
            detected = {
                (record["partition_field_value"], record["timestamp"])
                for record in selected
            }
            correct = len(detected & expected)
            missed = len(expected - detected)
            extra = len(detected - planned)
            precision = correct / len(detected) if detected else None
            recall = correct / len(expected) if expected else None
            label = "score et filtre de hausse" if filtered else "score seul"

            measurements.append({
                "analysis": name,
                "policy": label,
                "threshold": 25,
                "correct": correct,
                "missed_with_data": missed,
                "outside_incidents": extra,
                "precision": precision,
                "recall_on_observable_intervals": recall,
                "missing_bounds_kept": sum(
                    above_upper_bound(record) is None for record in candidates
                ) if filtered else 0,
            })
            precision_text = (
                f"{precision:.1%}" if precision is not None else "N/D"
            )
            recall_text = f"{recall:.1%}" if recall is not None else "N/D"
            print(f"\n{name} — {label}")
            print(f"{correct} corrects, {missed} manqués, {extra} hors incident")
            print(f"Précision={precision_text}, rappel={recall_text}")

            if filtered:
                for record in selected:
                    key = (
                        record["partition_field_value"], record["timestamp"]
                    )
                    if key not in planned:
                        remaining.append({
                            "analysis": name,
                            "date_utc": datetime.fromtimestamp(
                                record["timestamp"] / 1000, timezone.utc
                            ).isoformat(),
                            "service": record["partition_field_value"],
                            "score": record["record_score"],
                            "actual_ms": record["actual"][0] / 1_000_000,
                            "typical_ms": record["typical"][0] / 1_000_000,
                            "explanation": record.get(
                                "anomaly_score_explanation"
                            ),
                        })

    for filename, value in (
        ("current-latency-filter-comparison.json", measurements),
        ("remaining-latency-alerts.json", remaining),
    ):
        (REPORT / filename).write_text(
            json.dumps(value, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    print("\nSignalements hors incident conservés après filtrage :")
    for row in remaining:
        print(
            f"{row['analysis']} | {row['date_utc']} | "
            f"{row['service']} | score={row['score']:.2f} | "
            f"{row['actual_ms']:.1f} ms observées / "
            f"{row['typical_ms']:.1f} ms habituelles"
        )
    print("\nComparaison enregistrée ; résultats Elastic inchangés.")


if __name__ == "__main__":
    main()
