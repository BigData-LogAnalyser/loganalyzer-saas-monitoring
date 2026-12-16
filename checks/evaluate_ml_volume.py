"""Examiner les résultats du détecteur de volume sur la validation."""

from datetime import datetime, timezone
import json
from pathlib import Path

from setup_ml import call


JOB = "loganalyzer-volume-5m-v1"
BASE = Path.home() / ".local/state/loganalyzer/ml"
THRESHOLD = 25


def milliseconds(value):
    return int(
        datetime.fromisoformat(
            value.replace("Z", "+00:00")
        ).timestamp() * 1000
    )


def belongs(record, incident):
    return (
        record.get("partition_field_value") == incident["service"]
        and milliseconds(incident["start"])
        <= record["timestamp"]
        < milliseconds(incident["end"])
    )


def main():
    if call("/").get("cluster_name") != "loganalyzer-ml":
        raise RuntimeError("Cluster différent du laboratoire.")

    stats = call(f"/_ml/anomaly_detectors/{JOB}/_stats")
    job = stats["jobs"][0]
    if (
        job["state"] != "closed"
        or job["data_counts"]["processed_record_count"] != 170498
    ):
        raise RuntimeError("Analyse complète non confirmée.")

    plan = json.loads(
        (BASE / "data/validation-v1/validation-truth.json").read_text(
            encoding="utf-8"
        )
    )

    records = []
    while True:
        result = call(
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
        page = result["records"]
        records.extend(page)
        if len(records) >= result["count"]:
            break
        if not page:
            raise RuntimeError("Récupération des résultats incomplète.")

    lower = milliseconds(plan["start_inclusive"])
    upper = milliseconds(plan["end_exclusive"])
    records = [
        record for record in records
        if lower <= record["timestamp"] < upper
    ]

    incidents = [
        incident for incident in plan["incidents"]
        if incident["kind"] in ("volume_spike", "volume_drop")
    ]
    summary = []

    for incident in incidents:
        matching = [
            record for record in records if belongs(record, incident)
        ]
        flagged = [
            record for record in matching
            if record["record_score"] >= THRESHOLD
        ]
        maximum = max(
            (record["record_score"] for record in matching),
            default=0,
        )
        summary.append({
            "incident": incident["id"],
            "maximum_score": maximum,
            "records_above_threshold": len(flagged),
        })
        print(
            f"{incident['kind']} — {incident['service']} : "
            f"score maximal {maximum:.2f}, "
            f"{len(flagged)} résultats au seuil {THRESHOLD}"
        )

    outside = [
        record for record in records
        if record["record_score"] >= THRESHOLD
        and not any(belongs(record, incident) for incident in incidents)
    ]
    print(
        f"Résultats au seuil {THRESHOLD} hors des deux incidents "
        f"de volume : {len(outside)}"
    )
    print("Ces résultats supplémentaires restent à examiner.")

    folder = BASE / "reports" / (
        "volume-5m-validation-"
        + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    )
    folder.mkdir(parents=True, exist_ok=False)

    for filename, value in (
        ("records.json", records),
        ("job-stats.json", stats),
        ("summary.json", {
            "threshold": THRESHOLD,
            "incidents": summary,
            "outside_incident_records": len(outside),
        }),
    ):
        (folder / filename).write_text(
            json.dumps(value, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    print(f"Preuves enregistrées : {folder}")


if __name__ == "__main__":
    main()
