"""Tester les analyses de 15 minutes et une heure, sans changer les règles."""

from datetime import datetime, timezone
import json
from pathlib import Path

from compare_ml_volume_filter import outside_bounds
from evaluate_ml_volume_intervals import fetch_records, ms
from run_ml_volume_intervals import wait_finished
from setup_ml import call


BASE = Path.home() / ".local/state/loganalyzer/ml"


def main():
    if call("/").get("cluster_name") != "loganalyzer-ml":
        raise RuntimeError("Cluster différent du laboratoire.")

    plan = json.loads(
        (BASE / "data/test-volume-v1/test-volume-truth.json").read_text(
            encoding="utf-8"
        )
    )
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    folder = BASE / "reports" / f"volume-intervals-test-{stamp}"
    folder.mkdir(parents=True, exist_ok=False)
    measurements = []

    for span, step in (("15m", 900_000), ("1h", 3_600_000)):
        job_id = f"loganalyzer-volume-{span}-v1"
        feed_id = f"datafeed-{job_id}"
        stats = call(f"/_ml/anomaly_detectors/{job_id}/_stats")
        job = stats["jobs"][0]
        count = job["data_counts"]["processed_record_count"]

        if job["state"] != "closed":
            raise RuntimeError(f"Job encore actif : {job_id}")

        if count == 170498:
            (folder / f"{span}-before-test.json").write_text(
                json.dumps(stats, indent=2) + "\n", encoding="utf-8"
            )
            updated = call(
                f"/_ml/datafeeds/{feed_id}/_update",
                {"indices": [
                    "loganalyzer-logs-ml-train-v1",
                    "loganalyzer-logs-ml-validation-v1",
                    "loganalyzer-logs-ml-test-volume-v1",
                ]},
                "POST",
            )
            if updated.get("datafeed_id") != feed_id:
                raise RuntimeError("Modification du datafeed non confirmée.")

            opened = call(
                f"/_ml/anomaly_detectors/{job_id}/_open", method="POST"
            )
            if not opened.get("opened"):
                raise RuntimeError("Ouverture non confirmée.")

            started = call(
                f"/_ml/datafeeds/{feed_id}/_start",
                {
                    "start": plan["start_inclusive"],
                    "end": plan["end_exclusive"],
                },
                "POST",
            )
            if not started.get("started"):
                raise RuntimeError("Démarrage non confirmé.")

            stats = wait_finished(job_id, 227251)

        elif count != 227251:
            raise RuntimeError(f"Total traité inattendu : {job_id}, {count}")

        # Un intervalle est attendu s'il chevauche un incident.
        incident_keys = {}
        partial_keys = set()
        for incident in plan["incidents"]:
            lower = ms(incident["start"])
            upper = ms(incident["end"])
            keys = set()

            for bucket in range(lower // step * step, upper, step):
                key = (incident["service"], bucket)
                keys.add(key)
                if bucket < lower or bucket + step > upper:
                    partial_keys.add(key)

            incident_keys[incident["id"]] = keys

        expected = set().union(*incident_keys.values())
        records = fetch_records(
            job_id, plan["start_inclusive"], plan["end_exclusive"]
        )

        for filename, value in (
            (f"{span}-records.json", records),
            (f"{span}-stats.json", stats),
        ):
            (folder / filename).write_text(
                json.dumps(value, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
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
            found = sum(
                bool(detected & keys) for keys in incident_keys.values()
            )
            label = "score et filtre" if filtered else "score seul"

            details = [
                {
                    "incident": identifier,
                    "expected": len(keys),
                    "flagged": len(detected & keys),
                }
                for identifier, keys in incident_keys.items()
            ]
            measurements.append({
                "span": span,
                "policy": label,
                "threshold": 25,
                "label_rule": "tout intervalle chevauchant un incident",
                "expected_intervals": len(expected),
                "partially_affected_intervals": len(partial_keys),
                "partially_affected_flagged": len(detected & partial_keys),
                "correct": correct,
                "missed": missed,
                "outside_incidents": extra,
                "precision": precision,
                "recall": recall,
                "incidents_detected": found,
                "missing_bounds_kept": sum(
                    outside_bounds(record) is None for record in candidates
                ) if filtered else 0,
                "details": details,
            })

            precision_text = (
                f"{precision:.1%}" if precision is not None else "N/D"
            )
            print(f"\n{span} — {label}, seuil 25")
            print(
                f"{correct}/{len(expected)} corrects, "
                f"{missed} manqués, {extra} hors incident"
            )
            print(
                f"Incidents repérés : {found}/4 ; "
                f"précision={precision_text}, rappel={recall:.1%}"
            )
            print(
                f"Intervalles partiellement touchés : {len(partial_keys)}, "
                f"dont signalés : {len(detected & partial_keys)}"
            )
            for detail in details:
                print(
                    f"  {detail['incident']} : "
                    f"{detail['flagged']}/{detail['expected']}"
                )

    (folder / "metrics.json").write_text(
        json.dumps(measurements, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    (folder / "test-plan.json").write_text(
        json.dumps(plan, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"\nPreuves enregistrées : {folder}")


if __name__ == "__main__":
    main()
