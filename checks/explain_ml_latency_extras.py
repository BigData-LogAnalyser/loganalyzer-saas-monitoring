"""Examiner les requêtes derrière les signalements supplémentaires."""

from collections import defaultdict
import json

from evaluate_ml_latency import BASE, REPORT, STEP, ms


def main():
    metrics = json.loads(
        (REPORT / "current-latency-filter-comparison.json").read_text(
            encoding="utf-8"
        )
    )
    for row in metrics:
        print(
            f"{row['analysis']} — {row['policy']} : "
            f"{row['correct']} corrects, "
            f"{row['missed_with_data']} manqués, "
            f"{row['outside_incidents']} hors incident"
        )

    alerts = json.loads(
        (REPORT / "remaining-latency-alerts.json").read_text(
            encoding="utf-8"
        )
    )
    targets = {
        (row["analysis"], row["service"], ms(row["date_utc"]))
        for row in alerts
    }
    samples = defaultdict(list)

    with (
        BASE / "data/validation-v1/validation.jsonl"
    ).open(encoding="utf-8") as source:
        for line in source:
            event = json.loads(line)
            if event["event_type"] == "http":
                analysis, field = "http-latency", "response_time_ms"
            elif event["event_type"] == "sql":
                analysis, field = "sql-latency", "sql_duration_ms"
            else:
                continue

            bucket = ms(event["timestamp"]) // STEP * STEP
            key = (analysis, event["service"], bucket)
            if key in targets:
                samples[key].append(event[field])

    details = []
    print("\nRequêtes présentes dans les intervalles concernés :")
    for alert in alerts:
        key = (
            alert["analysis"], alert["service"], ms(alert["date_utc"])
        )
        values = samples[key]
        if not values:
            raise RuntimeError(f"Aucune requête retrouvée : {key}")

        detail = {
            **alert,
            "request_count": len(values),
            "durations_ms": values,
            "recomputed_mean_ms": sum(values) / len(values),
        }
        details.append(detail)
        print(
            f"{alert['analysis']} | {alert['date_utc']} | "
            f"{alert['service']} | {len(values)} requêtes | "
            f"moyenne={sum(values) / len(values):.1f} ms | "
            f"durées={values}"
        )

    (REPORT / "remaining-latency-alerts-samples.json").write_text(
        json.dumps(details, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
