"""Mesurer la détection par intervalle et par service."""

from datetime import datetime
import json
from pathlib import Path


BASE = Path.home() / ".local/state/loganalyzer/ml"
REPORT = (
    BASE / "reports/volume-5m-validation-20261216T090926171312Z"
)


def milliseconds(value):
    return int(
        datetime.fromisoformat(
            value.replace("Z", "+00:00")
        ).timestamp() * 1000
    )


def main():
    records = json.loads(
        (REPORT / "records.json").read_text(encoding="utf-8")
    )
    plan = json.loads(
        (BASE / "data/validation-v1/validation-truth.json").read_text(
            encoding="utf-8"
        )
    )

    expected = set()
    for incident in plan["incidents"]:
        if incident["kind"] not in ("volume_spike", "volume_drop"):
            continue
        for timestamp in range(
            milliseconds(incident["start"]),
            milliseconds(incident["end"]),
            300_000,
        ):
            expected.add((incident["service"], timestamp))

    measurements = []
    for threshold in (25, 50, 75):
        detected = {
            (record["partition_field_value"], record["timestamp"])
            for record in records
            if record["record_score"] >= threshold
        }

        correct = len(detected & expected)
        missed = len(expected - detected)
        extra = len(detected - expected)
        precision = correct / len(detected) if detected else None
        recall = correct / len(expected) if expected else None

        measurements.append({
            "threshold": threshold,
            "unit": "intervalle de 5 minutes et service",
            "expected_intervals": len(expected),
            "correctly_flagged": correct,
            "missed": missed,
            "flagged_outside_incidents": extra,
            "precision": precision,
            "recall": recall,
        })

        precision_text = (
            f"{precision:.1%}" if precision is not None else "N/D"
        )
        recall_text = f"{recall:.1%}" if recall is not None else "N/D"
        print(
            f"Seuil {threshold} : {correct} corrects, "
            f"{missed} manqués, {extra} hors incident ; "
            f"précision={precision_text}, rappel={recall_text}"
        )

    (REPORT / "interval-metrics.json").write_text(
        json.dumps(measurements, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print("Bilan enregistré : interval-metrics.json")


if __name__ == "__main__":
    main()
