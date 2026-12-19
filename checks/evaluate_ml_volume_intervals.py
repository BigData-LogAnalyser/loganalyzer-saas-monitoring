"""Évaluer les jobs de 15 minutes et une heure sur la validation."""

from datetime import datetime, timezone
import json
from pathlib import Path

from compare_ml_volume_filter import outside_bounds
from setup_ml import call


BASE = Path.home() / ".local/state/loganalyzer/ml"


def ms(value):
    return int(
        datetime.fromisoformat(
            value.replace("Z", "+00:00")
        ).timestamp() * 1000
    )


def fetch_records(job_id, start, end):
    records = []
    while True:
        result = call(
            f"/_ml/anomaly_detectors/{job_id}/results/records",
            {
                "start": start,
                "end": end,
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

    return [
        record for record in records
        if ms(start) <= record["timestamp"] < ms(end)
    ]


def main():
    if call("/").get("cluster_name") != "loganalyzer-ml":
        raise RuntimeError("Cluster différent du laboratoire.")

    plan = json.loads(
        (BASE / "data/validation-v1/validation-truth.json").read_text(
            encoding="utf-8"
        )
    )
    incidents = [
        incident for incident in plan["incidents"]
        if incident["kind"] in ("volume_spike", "volume_drop")
    ]
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    folder = BASE / "reports" / f"volume-intervals-validation-{stamp}"
    folder.mkdir(parents=True, exist_ok=False)
    measurements = []

    for span, step in (("15m", 900_000), ("1h", 3_600_000)):
        job_id = f"loganalyzer-volume-{span}-v1"
        stats = call(f"/_ml/anomaly_detectors/{job_id}/_stats")
        job = stats["jobs"][0]
        if (
            job["state"] != "closed"
            or job["data_counts"]["processed_record_count"] != 170498
        ):
            raise RuntimeError(f"Traitement non confirmé : {job_id}")

        incident_keys = {}
        for incident in incidents:
            start = ms(incident["start"])
            end = ms(incident["end"])
            if start % step or end % step:
                raise RuntimeError("Incident non aligné avec les intervalles.")
            incident_keys[incident["id"]] = {
                (incident["service"], timestamp)
                for timestamp in range(start, end, step)
            }

        expected = set().union(*incident_keys.values())
        records = fetch_records(
            job_id, plan["start_inclusive"], plan["end_exclusive"]
        )
        (folder / f"{span}-records.json").write_text(
            json.dumps(records, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        (folder / f"{span}-stats.json").write_text(
            json.dumps(stats, indent=2) + "\n", encoding="utf-8"
        )

        candidates = [
            record for record in records if record["record_score"] >= 25
        ]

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
            precision = correct / len(detected) if detected else None
            recall = correct / len(expected)
            incident_count = sum(
                bool(detected & keys) for keys in incident_keys.values()
            )
            label = "score et filtre" if filtered else "score seul"

            measurements.append({
                "span": span,
                "threshold": 25,
                "policy": label,
                "expected_intervals": len(expected),
                "correct": correct,
                "missed": missed,
                "outside_incidents": extra,
                "precision": precision,
                "recall": recall,
                "incidents_detected": incident_count,
                "missing_bounds_kept": sum(
                    outside_bounds(record) is None for record in candidates
                ) if filtered else 0,
            })

            precision_text = (
                f"{precision:.1%}" if precision is not None else "N/D"
            )
            print(f"\n{span} — {label}, seuil 25")
            print(
                f"{correct}/{len(expected)} intervalles corrects, "
                f"{missed} manqués, {extra} hors incident"
            )
            print(
                f"Incidents repérés : {incident_count}/2 ; "
                f"précision={precision_text}, rappel={recall:.1%}"
            )

    (folder / "metrics.json").write_text(
        json.dumps(measurements, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"\nPreuves enregistrées : {folder}")


if __name__ == "__main__":
    main()
