"""Évaluer la politique candidate de notification des lenteurs."""

from collections import defaultdict
import json
from pathlib import Path

from compare_ml_latency_filter import above_upper_bound
from evaluate_ml_latency import BASE, REPORT, STEP, ms


def main():
    policy = json.loads(
        Path("elasticsearch/ml/latency-alert-policy.json").read_text(
            encoding="utf-8"
        )
    )
    plan = json.loads(
        (BASE / "data/validation-v1/validation-truth.json").read_text(
            encoding="utf-8"
        )
    )

    durations = defaultdict(list)
    with (
        BASE / "data/validation-v1/validation.jsonl"
    ).open(encoding="utf-8") as source:
        for line in source:
            event = json.loads(line)
            if event["event_type"] == "http":
                name, field = "http-latency", "response_time_ms"
            elif event["event_type"] == "sql":
                name, field = "sql-latency", "sql_duration_ms"
            else:
                continue

            bucket = ms(event["timestamp"]) // STEP * STEP
            durations[(name, event["service"], bucket)].append(event[field])

    measurements = []
    for name, kind in (
        ("http-latency", "http_latency"),
        ("sql-latency", "sql_latency"),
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
        expected = {
            key for key in planned
            if (name, key[0], key[1]) in durations
        }
        records = json.loads(
            (REPORT / f"{name}-records.json").read_text(encoding="utf-8")
        )
        limit = policy["mean_duration_must_exceed_ms"][name]

        for mode in ("score seul", "score et bornes", "notification importante"):
            detected = set()
            for record in records:
                if record["record_score"] < policy["score_threshold"]:
                    continue
                if (
                    mode != "score seul"
                    and above_upper_bound(record) is False
                ):
                    continue

                key = (
                    record["partition_field_value"], record["timestamp"]
                )
                if mode == "notification importante":
                    values = durations.get((name, key[0], key[1]))
                    if not values:
                        raise RuntimeError("Requêtes sources introuvables.")
                    if sum(values) / len(values) <= limit:
                        continue

                detected.add(key)

            correct = len(detected & expected)
            missed = len(expected - detected)
            extra = len(detected - planned)
            measurements.append({
                "analysis": name,
                "policy": mode,
                "correct": correct,
                "missed_with_data": missed,
                "outside_incidents": extra,
                "mean_duration_limit_ms": (
                    limit if mode == "notification importante" else None
                ),
            })
            print(
                f"{name} — {mode} : {correct} corrects, "
                f"{missed} manqués, {extra} hors incident"
            )

    (REPORT / "operational-alert-policy-comparison.json").write_text(
        json.dumps({
            "candidate_policy": policy,
            "measurements": measurements,
        }, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print("\nComparaison enregistrée. Aucune notification envoyée.")


if __name__ == "__main__":
    main()
