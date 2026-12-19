"""Évaluer la règle de volume sur la semaine de test séparée."""

from datetime import datetime, timezone
import json
from pathlib import Path
import time

from compare_ml_volume_filter import outside_bounds
from setup_ml import call


BASE = Path.home() / ".local/state/loganalyzer/ml"
JOB = "loganalyzer-volume-5m-v1"


def ms(value):
    return int(
        datetime.fromisoformat(
            value.replace("Z", "+00:00")
        ).timestamp() * 1000
    )


def main():
    if call("/").get("cluster_name") != "loganalyzer-ml":
        raise RuntimeError("Cluster différent du laboratoire.")

    deadline = time.monotonic() + 60
    while True:
        stats = call(f"/_ml/anomaly_detectors/{JOB}/_stats")
        job = stats["jobs"][0]
        count = job["data_counts"]["processed_record_count"]
        if job["state"] == "closed":
            if count != 227251:
                raise RuntimeError(f"Total traité inattendu : {count}")
            break
        if time.monotonic() >= deadline:
            raise SystemExit(
                "Traitement encore en cours. Relancer uniquement : "
                "python3 checks/evaluate_ml_volume_test.py"
            )
        time.sleep(3)

    plan = json.loads(
        (BASE / "data/test-volume-v1/test-volume-truth.json").read_text(
            encoding="utf-8"
        )
    )
    records = []
    while True:
        response = call(
            f"/_ml/anomaly_detectors/{JOB}/results/records",
            {
                "start": plan["start_inclusive"],
                "end": plan["end_exclusive"],
                "exclude_interim": True,
                "record_score": 0,
                "sort": "timestamp",
                "desc": False,
                "page": {"from": len(records), "size": 1000},
            },
            "POST",
        )
        page = response["records"]
        records.extend(page)
        if len(records) >= response["count"]:
            break
        if not page:
            raise RuntimeError("Résultats incomplets.")

    records = [
        record for record in records
        if ms(plan["start_inclusive"])
        <= record["timestamp"]
        < ms(plan["end_exclusive"])
    ]

    incident_keys = {}
    for incident in plan["incidents"]:
        incident_keys[incident["id"]] = {
            (incident["service"], timestamp)
            for timestamp in range(
                ms(incident["start"]), ms(incident["end"]), 300_000
            )
        }
    expected = set().union(*incident_keys.values())
    measurements = []

    for filtered in (False, True):
        candidates = [
            record for record in records if record["record_score"] >= 25
        ]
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
        precision = correct / len(detected) if detected else None
        recall = correct / len(expected)
        incidents_detected = sum(
            bool(detected & keys) for keys in incident_keys.values()
        )
        label = "score et filtre" if filtered else "score seul"

        print(f"\nMéthode : {label}, seuil 25")
        print(f"Intervalles : {correct} corrects, {missed} manqués")
        print(f"Signalements hors incident : {extra}")
        print(f"Incidents repérés : {incidents_detected}/4")
        print(
            "Précision : "
            + (f"{precision:.1%}" if precision is not None else "N/D")
        )
        print(f"Rappel par intervalle : {recall:.1%}")

        details = []
        for identifier, keys in incident_keys.items():
            found = sorted(detected & keys, key=lambda key: key[1])
            delay = (
                (found[0][1] - min(key[1] for key in keys)) / 60000
                if found else None
            )
            detail = {
                "incident": identifier,
                "expected_intervals": len(keys),
                "flagged_intervals": len(found),
                "first_flag_bucket_delay_minutes": delay,
            }
            details.append(detail)
            print(f"  {identifier} : {len(found)}/{len(keys)} intervalles")

        measurements.append({
            "policy": label,
            "threshold": 25,
            "correct": correct,
            "missed": missed,
            "outside_incidents": extra,
            "precision": precision,
            "interval_recall": recall,
            "incidents_detected": incidents_detected,
            "missing_bounds_kept": sum(
                outside_bounds(record) is None for record in candidates
            ) if filtered else 0,
            "details": details,
        })

    folder = BASE / "reports" / (
        "volume-5m-test-"
        + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    )
    folder.mkdir(parents=True, exist_ok=False)
    for filename, value in (
        ("records.json", records),
        ("job-stats.json", stats),
        ("metrics.json", measurements),
        ("test-plan.json", plan),
    ):
        (folder / filename).write_text(
            json.dumps(value, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    print(f"\nPreuves enregistrées : {folder}")
    print(
        "Les délais indiquent le début du premier intervalle signalé, "
        "pas le délai réel d'une notification."
    )


if __name__ == "__main__":
    main()
