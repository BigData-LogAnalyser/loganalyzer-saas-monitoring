"""Indexer les taux regroupés et évaluer le job HTTP v2."""

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from urllib.error import HTTPError

from compare_ml_latency_filter import above_upper_bound
from evaluate_ml_volume_intervals import fetch_records, ms
from import_ml import send_batch
from run_ml_volume_intervals import wait_finished
from setup_ml import call


BASE = Path.home() / ".local/state/loganalyzer/ml"
DATA = BASE / "data/http-rates-v2"


def main():
    if call("/").get("cluster_name") != "loganalyzer-ml":
        raise RuntimeError("Cluster différent du laboratoire.")

    manifests = json.loads(
        (DATA / "manifest.json").read_text(encoding="utf-8")
    )
    if {row["corpus"] for row in manifests} != {"train", "validation"}:
        raise RuntimeError("Liste des corpus inattendue.")

    # Vérifier les fichiers et toutes les cibles avant écriture.
    for row in manifests:
        path = DATA / f"{row['corpus']}.jsonl"
        if hashlib.sha256(path.read_bytes()).hexdigest() != row["sha256"]:
            raise RuntimeError(f"Empreinte incorrecte : {path.name}")
        index = f"loganalyzer-ml-http-rates-v2-{row['corpus']}"
        try:
            call(f"/{index}")
        except HTTPError as error:
            if error.code != 404:
                raise
        else:
            raise RuntimeError(f"Index déjà présent : {index}")

    mapping = {
        "settings": {"number_of_shards": 1, "number_of_replicas": 0},
        "mappings": {
            "dynamic": "strict",
            "properties": {
                "@timestamp": {"type": "date"},
                "service": {"properties": {"name": {"type": "keyword"}}},
                "event": {"properties": {"id": {"type": "keyword"}}},
                "source_corpus": {"type": "keyword"},
                "http_request_count": {"type": "long"},
                "http_error_count": {"type": "long"},
                "http_error_rate": {"type": "double"},
            },
        },
    }

    for row in manifests:
        index = f"loganalyzer-ml-http-rates-v2-{row['corpus']}"
        created = call(f"/{index}?wait_for_active_shards=1", mapping, "PUT")
        if not created.get("acknowledged"):
            raise RuntimeError("Création d'index non confirmée.")

        batch = []
        with (DATA / row["file"]).open(encoding="utf-8") as source:
            for line in source:
                batch.append(json.loads(line))
                if len(batch) == 500:
                    send_batch(index, batch)
                    batch = []
            if batch:
                send_batch(index, batch)

        call(f"/{index}/_refresh", method="POST")
        actual = call(f"/{index}/_count")["count"]
        if actual != row["observations"]:
            raise RuntimeError("Nombre d'observations indexées incorrect.")
        print(f"Indexé : {index} — {actual} observations", flush=True)

    job_id = "loganalyzer-http-error-rate-5m-v2"
    feed_id = f"datafeed-{job_id}"
    job = json.loads(Path(
        "elasticsearch/ml/jobs/http-error-rate-aggregated-5m.json"
    ).read_text())
    feed = json.loads(Path(
        "elasticsearch/ml/datafeeds/http-error-rate-aggregated-5m.json"
    ).read_text())

    if call(
        f"/_ml/anomaly_detectors/{job_id}", job, "PUT"
    ).get("job_id") != job_id:
        raise RuntimeError("Création du job non confirmée.")
    if call(
        f"/_ml/datafeeds/{feed_id}", feed, "PUT"
    ).get("datafeed_id") != feed_id:
        raise RuntimeError("Création du datafeed non confirmée.")

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    folder = BASE / "reports" / f"http-errors-v2-validation-{stamp}"
    folder.mkdir(parents=True, exist_ok=False)
    train_count = next(
        row["observations"] for row in manifests if row["corpus"] == "train"
    )
    total = sum(row["observations"] for row in manifests)

    for phase, start, end, expected in (
        (
            "training", "2026-11-01T00:00:00Z",
            "2026-11-15T00:00:00Z", train_count,
        ),
        (
            "validation", "2026-11-15T00:00:00Z",
            "2026-11-22T00:00:00Z", total,
        ),
    ):
        if not call(
            f"/_ml/anomaly_detectors/{job_id}/_open", method="POST"
        ).get("opened"):
            raise RuntimeError("Ouverture non confirmée.")
        if not call(
            f"/_ml/datafeeds/{feed_id}/_start",
            {"start": start, "end": end},
            "POST",
        ).get("started"):
            raise RuntimeError("Démarrage non confirmé.")

        stats = wait_finished(job_id, expected)
        (folder / f"{phase}-stats.json").write_text(
            json.dumps(stats, indent=2) + "\n", encoding="utf-8"
        )
        print(f"OK — {phase} : {expected} observations cumulées", flush=True)

    records = fetch_records(
        job_id, "2026-11-15T00:00:00Z", "2026-11-22T00:00:00Z"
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

    measurements = []
    for filtered in (False, True):
        selected = [
            record for record in records
            if record["record_score"] >= 25
            and (not filtered or above_upper_bound(record) is not False)
        ]
        detected = {
            (record["partition_field_value"], record["timestamp"])
            for record in selected
        }
        correct = len(detected & expected)
        missed = len(expected - detected)
        extra = len(detected - expected)
        label = "score et borne haute" if filtered else "score seul"
        measurements.append({
            "policy": label,
            "threshold": 25,
            "correct": correct,
            "missed": missed,
            "outside_incident": extra,
            "missing_bounds_kept": sum(
                above_upper_bound(record) is None
                for record in records if record["record_score"] >= 25
            ) if filtered else 0,
        })
        print(
            f"\n{label} : {correct}/{len(expected)} corrects, "
            f"{missed} manqués, {extra} hors incident"
        )

    print("\nTrois scores les plus élevés :")
    for record in sorted(
        records, key=lambda row: row["record_score"], reverse=True
    )[:3]:
        print(
            f"{record['partition_field_value']} | "
            f"score={record['record_score']:.2f} | "
            f"taux={record['actual'][0]:.1%} | "
            f"habituel={record['typical'][0]:.1%}"
        )

    for filename, value in (
        ("records.json", records),
        ("metrics.json", measurements),
    ):
        (folder / filename).write_text(
            json.dumps(value, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    print(f"\nPreuves enregistrées : {folder}")


if __name__ == "__main__":
    main()
