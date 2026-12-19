"""Comparer le score seul à un filtre du volume courant."""

from datetime import datetime
import json
import math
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


def outside_bounds(record):
    """Retourner None si les informations sont insuffisantes."""
    explanation = record.get("anomaly_score_explanation") or {}
    actual = record.get("actual")
    lower = explanation.get("lower_confidence_bound")
    upper = explanation.get("upper_confidence_bound")

    if not isinstance(actual, list) or len(actual) != 1:
        return None

    values = (actual[0], lower, upper)
    if not all(
        type(value) in (int, float) and math.isfinite(value)
        for value in values
    ):
        return None
    if lower > upper:
        return None

    return actual[0] < lower or actual[0] > upper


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
        if incident["kind"] in ("volume_spike", "volume_drop"):
            expected.update(
                (incident["service"], timestamp)
                for timestamp in range(
                    milliseconds(incident["start"]),
                    milliseconds(incident["end"]),
                    300_000,
                )
            )

    results = []
    for threshold in (25, 50):
        candidates = [
            record for record in records
            if record["record_score"] >= threshold
        ]
        unknown = sum(
            outside_bounds(record) is None for record in candidates
        )

        for filtered in (False, True):
            selected = [
                record for record in candidates
                if not filtered or outside_bounds(record) is not False
            ]
            detected = {
                (record["partition_field_value"], record["timestamp"])
                for record in selected
            }
            correct = len(detected & expected)
            missed = len(expected - detected)
            extra = len(detected - expected)

            row = {
                "threshold": threshold,
                "policy": (
                    "score_and_current_volume_bounds"
                    if filtered else "score_only"
                ),
                "correct": correct,
                "missed": missed,
                "outside_incidents": extra,
                "missing_bounds_kept": unknown if filtered else 0,
                "precision": correct / len(detected) if detected else None,
                "recall": correct / len(expected) if expected else None,
            }
            results.append(row)
            label = "avec filtre" if filtered else "score seul"
            print(
                f"Seuil {threshold}, {label} : "
                f"{correct} corrects, {missed} manqués, "
                f"{extra} hors incident"
            )
            if filtered:
                print(f"  Bornes indisponibles, résultats conservés : {unknown}")

    (REPORT / "current-volume-filter-comparison.json").write_text(
        json.dumps(results, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print("Comparaison enregistrée ; résultats Elastic inchangés.")


if __name__ == "__main__":
    main()
