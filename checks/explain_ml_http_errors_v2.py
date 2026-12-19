"""Examiner les signalements supplémentaires et les manqués du job v2."""

from collections import defaultdict
from datetime import datetime, timezone
import json
from pathlib import Path

from compare_ml_latency_filter import above_upper_bound
from evaluate_ml_volume_intervals import ms


BASE = Path.home() / ".local/state/loganalyzer/ml"
REPORT = BASE / "reports/http-errors-v2-validation-20261216T141713394950Z"


def main():
    records = json.loads(
        (REPORT / "records.json").read_text(encoding="utf-8")
    )
    plan = json.loads(
        (BASE / "data/validation-v1/validation-truth.json").read_text(
            encoding="utf-8"
        )
    )
    incident = next(
        row for row in plan["incidents"] if row["kind"] == "http_errors"
    )
    expected = {
        (incident["service"], bucket)
        for bucket in range(
            ms(incident["start"]), ms(incident["end"]), 300_000
        )
    }

    observations = {}
    with (
        BASE / "data/http-rates-v2/validation.jsonl"
    ).open(encoding="utf-8") as source:
        for line in source:
            row = json.loads(line)
            observations[(row["service"]["name"], ms(row["@timestamp"]))] = row

    by_key = defaultdict(list)
    detected = set()
    for record in records:
        key = (record["partition_field_value"], record["timestamp"])
        by_key[key].append(record)
        if (
            record["record_score"] >= 25
            and above_upper_bound(record) is not False
        ):
            detected.add(key)

    details = []
    for category, keys in (
        ("HORS INCIDENT", detected - expected),
        ("MANQUÉ", expected - detected),
    ):
        print(f"\n{category}")
        for key in sorted(keys, key=lambda value: (value[1], value[0])):
            observation = observations.get(key)
            if observation is None:
                raise RuntimeError(f"Observation source introuvable : {key}")

            best = max(
                by_key[key],
                key=lambda row: row["record_score"],
                default=None,
            )
            date = datetime.fromtimestamp(
                key[1] / 1000, timezone.utc
            ).isoformat()
            score = best["record_score"] if best else None
            explanation = (
                best.get("anomaly_score_explanation") if best else None
            )
            detail = {
                "category": category,
                "date_utc": date,
                "service": key[0],
                "requests": observation["http_request_count"],
                "errors": observation["http_error_count"],
                "rate": observation["http_error_rate"],
                "score": score,
                "above_upper_bound": (
                    above_upper_bound(best) if best else None
                ),
                "explanation": explanation,
            }
            details.append(detail)

            score_text = f"{score:.2f}" if score is not None else "non disponible"
            print(
                f"{date} | {key[0]} | "
                f"{detail['errors']}/{detail['requests']} erreurs "
                f"({detail['rate']:.1%}) | score={score_text}"
            )

    (REPORT / "diagnostic-intervals.json").write_text(
        json.dumps(details, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print("\nDiagnostic enregistré.")


if __name__ == "__main__":
    main()
