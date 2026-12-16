"""Apprendre et analyser les lenteurs HTTP et SQL du laboratoire."""

from datetime import datetime, timezone
import json
from pathlib import Path

from evaluate_ml_volume_intervals import fetch_records
from run_ml_volume_intervals import wait_finished
from setup_ml import call


BASE = Path.home() / ".local/state/loganalyzer/ml/reports"


def main():
    if call("/").get("cluster_name") != "loganalyzer-ml":
        raise RuntimeError("Cluster différent du laboratoire.")

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    folder = BASE / f"latency-validation-{stamp}"
    folder.mkdir(parents=True, exist_ok=False)

    for name in ("http-latency", "sql-latency"):
        job = json.loads(
            Path(f"elasticsearch/ml/jobs/{name}-5m.json").read_text()
        )
        feed = json.loads(
            Path(f"elasticsearch/ml/datafeeds/{name}-5m.json").read_text()
        )
        job_id = feed["job_id"]
        feed_id = f"datafeed-{job_id}"

        created = call(f"/_ml/anomaly_detectors/{job_id}", job, "PUT")
        if created.get("job_id") != job_id:
            raise RuntimeError("Création du job non confirmée.")
        created = call(f"/_ml/datafeeds/{feed_id}", feed, "PUT")
        if created.get("datafeed_id") != feed_id:
            raise RuntimeError("Création du datafeed non confirmée.")

        for phase, start, end in (
            (
                "training", "2026-11-01T00:00:00Z",
                "2026-11-15T00:00:00Z",
            ),
            (
                "validation", "2026-11-15T00:00:00Z",
                "2026-11-22T00:00:00Z",
            ),
        ):
            # Le compteur ML est cumulatif depuis le début du job.
            query = {
                "bool": {
                    "filter": [
                        feed["query"],
                        {"range": {"@timestamp": {
                            "gte": "2026-11-01T00:00:00Z",
                            "lt": end,
                        }}},
                    ]
                }
            }
            indices = ",".join(feed["indices"])
            expected = call(
                f"/{indices}/_count", {"query": query}, "POST"
            )["count"]
            if expected == 0:
                raise RuntimeError("Aucun événement correspondant.")

            opened = call(
                f"/_ml/anomaly_detectors/{job_id}/_open", method="POST"
            )
            if not opened.get("opened"):
                raise RuntimeError("Ouverture non confirmée.")

            started = call(
                f"/_ml/datafeeds/{feed_id}/_start",
                {"start": start, "end": end},
                "POST",
            )
            if not started.get("started"):
                raise RuntimeError("Démarrage non confirmé.")

            stats = wait_finished(job_id, expected)
            (folder / f"{name}-{phase}-stats.json").write_text(
                json.dumps(stats, indent=2) + "\n", encoding="utf-8"
            )
            print(
                f"OK — {name}, {phase} : "
                f"{expected} événements cumulés",
                flush=True,
            )

        records = fetch_records(
            job_id, "2026-11-15T00:00:00Z", "2026-11-22T00:00:00Z"
        )
        (folder / f"{name}-records.json").write_text(
            json.dumps(records, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

        print(f"Résultats les plus élevés pour {name} :")
        for record in sorted(
            records, key=lambda row: row["record_score"], reverse=True
        )[:3]:
            date = datetime.fromtimestamp(
                record["timestamp"] / 1000, timezone.utc
            ).isoformat()
            actual = record["actual"][0] / 1_000_000
            typical = record["typical"][0] / 1_000_000
            print(
                f"  {date} | {record['partition_field_value']} | "
                f"score={record['record_score']:.2f} | "
                f"durée moyenne={actual:.1f} ms | "
                f"habituelle estimée={typical:.1f} ms"
            )

    print(f"Preuves enregistrées : {folder}")


if __name__ == "__main__":
    main()
