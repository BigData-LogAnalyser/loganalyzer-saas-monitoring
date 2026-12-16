"""Examiner les intervalles de test non signalés au seuil 25."""

from collections import Counter, defaultdict
from datetime import datetime, timezone
import json
from pathlib import Path


BASE = Path.home() / ".local/state/loganalyzer/ml"
REPORT = BASE / "reports/volume-5m-test-20261216T104922099561Z"


def ms(value):
    return int(
        datetime.fromisoformat(
            value.replace("Z", "+00:00")
        ).timestamp() * 1000
    )


def main():
    plan = json.loads(
        (REPORT / "test-plan.json").read_text(encoding="utf-8")
    )
    records = json.loads(
        (REPORT / "records.json").read_text(encoding="utf-8")
    )

    volumes = Counter()
    source = BASE / "data/test-volume-v1/test-volume.jsonl"
    with source.open(encoding="utf-8") as events:
        for line in events:
            event = json.loads(line)
            bucket = ms(event["timestamp"]) // 300_000 * 300_000
            volumes[(event["service"], bucket)] += 1

    by_interval = defaultdict(list)
    for record in records:
        key = (record["partition_field_value"], record["timestamp"])
        by_interval[key].append(record)

    missed = []
    for incident in plan["incidents"]:
        for bucket in range(
            ms(incident["start"]), ms(incident["end"]), 300_000
        ):
            key = (incident["service"], bucket)
            candidates = by_interval.get(key, [])

            if any(row["record_score"] >= 25 for row in candidates):
                continue

            best = max(
                candidates,
                key=lambda row: row["record_score"],
                default=None,
            )
            date = datetime.fromtimestamp(
                bucket / 1000, timezone.utc
            ).isoformat()

            detail = {
                "incident": incident["id"],
                "date_utc": date,
                "service": incident["service"],
                "observed_logs": volumes[key],
                "record_score": best["record_score"] if best else None,
                "typical": best.get("typical") if best else None,
                "explanation": (
                    best.get("anomaly_score_explanation") if best else None
                ),
                "reason": (
                    "score inférieur à 25"
                    if best else "aucun résultat d'anomalie retourné"
                ),
            }
            missed.append(detail)

            score = (
                f"{best['record_score']:.2f}"
                if best else "non disponible"
            )
            print(
                f"{date} | {incident['service']} | "
                f"volume={volumes[key]} | score={score} | "
                f"{detail['reason']}"
            )

    (REPORT / "missed-intervals.json").write_text(
        json.dumps(missed, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"\nIntervalles manqués examinés : {len(missed)}")


if __name__ == "__main__":
    main()
