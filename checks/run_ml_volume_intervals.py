"""Exécuter les analyses de volume sur 15 minutes et une heure."""

from datetime import datetime, timezone
import json
from pathlib import Path
import time

from setup_ml import call


BASE = Path.home() / ".local/state/loganalyzer/ml/reports"


def wait_finished(job_id, expected):
    deadline = time.monotonic() + 120
    while True:
        result = call(f"/_ml/anomaly_detectors/{job_id}/_stats")
        job = result["jobs"][0]
        count = job["data_counts"]["processed_record_count"]

        if job["state"] == "failed":
            raise RuntimeError(f"Job en échec : {job_id}")
        if job["state"] == "closed":
            if count != expected:
                raise RuntimeError(
                    f"{job_id} : {count} événements au lieu de {expected}"
                )
            return result
        if time.monotonic() >= deadline:
            raise RuntimeError(
                f"{job_id} encore en cours : conserver la sortie "
                "et vérifier son état avant toute relance."
            )
        time.sleep(3)


def main():
    if call("/").get("cluster_name") != "loganalyzer-ml":
        raise RuntimeError("Cluster différent du laboratoire.")

    for span in ("15m", "1h"):
        job_id = f"loganalyzer-volume-{span}-v1"
        feed_id = f"datafeed-{job_id}"

        job = json.loads(
            Path(f"elasticsearch/ml/jobs/volume-{span}.json").read_text()
        )
        feed = json.loads(
            Path(f"elasticsearch/ml/datafeeds/volume-{span}.json").read_text()
        )
        # Les nouveaux jobs ne lisent pas le corpus de test à cette étape.
        feed["indices"] = [
            "loganalyzer-logs-ml-train-v1",
            "loganalyzer-logs-ml-validation-v1",
        ]

        created = call(f"/_ml/anomaly_detectors/{job_id}", job, "PUT")
        if created.get("job_id") != job_id:
            raise RuntimeError("Création du job non confirmée.")
        created = call(f"/_ml/datafeeds/{feed_id}", feed, "PUT")
        if created.get("datafeed_id") != feed_id:
            raise RuntimeError("Création du datafeed non confirmée.")

        for phase, start, end, expected in (
            (
                "training", "2026-11-01T00:00:00Z",
                "2026-11-15T00:00:00Z", 112969,
            ),
            (
                "validation", "2026-11-15T00:00:00Z",
                "2026-11-22T00:00:00Z", 170498,
            ),
        ):
            opened = call(
                f"/_ml/anomaly_detectors/{job_id}/_open", method="POST"
            )
            if not opened.get("opened"):
                raise RuntimeError("Ouverture du job non confirmée.")

            started = call(
                f"/_ml/datafeeds/{feed_id}/_start",
                {"start": start, "end": end},
                "POST",
            )
            if not started.get("started"):
                raise RuntimeError("Démarrage non confirmé.")

            stats = wait_finished(job_id, expected)
            stamp = datetime.now(timezone.utc).strftime(
                "%Y%m%dT%H%M%S%fZ"
            )
            folder = BASE / f"volume-{span}-{phase}-{stamp}"
            folder.mkdir(parents=True, exist_ok=False)
            (folder / "job-stats.json").write_text(
                json.dumps(stats, indent=2) + "\n", encoding="utf-8"
            )

            memory = stats["jobs"][0]["model_size_stats"]["memory_status"]
            print(
                f"OK — {span}, {phase} : "
                f"{expected} événements cumulés, mémoire={memory}",
                flush=True,
            )

    print("Les deux analyses sont prêtes à être évaluées.")


if __name__ == "__main__":
    main()
