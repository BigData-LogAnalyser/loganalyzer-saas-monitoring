"""Comparer les règles candidates de signalement des erreurs HTTP."""

import json
from pathlib import Path

from compare_ml_latency_filter import above_upper_bound
from evaluate_ml_volume_intervals import ms


BASE = Path.home() / ".local/state/loganalyzer/ml"
REPORT = BASE / "reports/http-errors-v2-validation-20261216T141713394950Z"


def main():
    policy = json.loads(
        Path("elasticsearch/ml/http-error-alert-policy.json").read_text(
            encoding="utf-8"
        )
    )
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
            observations[
                (row["service"]["name"], ms(row["@timestamp"]))
            ] = row

    measurements = []
    for minimum in (0, policy["minimum_http_requests_per_5m"]):
        detected = set()
        for record in records:
            if record["record_score"] < policy["score_threshold"]:
                continue
            if above_upper_bound(record) is False:
                continue

            key = (record["partition_field_value"], record["timestamp"])
            observation = observations.get(key)
            if observation is None:
                raise RuntimeError("Observation source introuvable.")
            if observation["http_request_count"] < minimum:
                continue
            detected.add(key)

        correct = len(detected & expected)
        missed = len(expected - detected)
        extra = len(detected - expected)
        precision = correct / len(detected) if detected else None
        recall = correct / len(expected)
        first = min(
            (key[1] for key in detected & expected),
            default=None,
        )
        delay = (
            (first - ms(incident["start"])) / 60000
            if first is not None else None
        )

        row = {
            "minimum_requests": minimum,
            "correct": correct,
            "missed": missed,
            "outside_incident": extra,
            "precision": precision,
            "recall": recall,
            "first_flag_bucket_delay_minutes": delay,
        }
        measurements.append(row)
        precision_text = (
            f"{precision:.1%}" if precision is not None else "N/D"
        )
        print(
            f"Minimum {minimum} requêtes : {correct}/24 corrects, "
            f"{missed} manqués, {extra} hors incident"
        )
        print(
            f"Précision={precision_text}, rappel={recall:.1%}, "
            f"décalage du premier intervalle signalé={delay} min"
        )

    (REPORT / "minimum-volume-policy-comparison.json").write_text(
        json.dumps({
            "candidate_policy": policy,
            "measurements": measurements,
        }, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print("Comparaison enregistrée. Aucun résultat Elastic modifié.")


if __name__ == "__main__":
    main()
