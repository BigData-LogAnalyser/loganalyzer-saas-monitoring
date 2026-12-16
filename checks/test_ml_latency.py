"""Analyser le test des lenteurs et évaluer la politique fixée."""

from collections import defaultdict
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path

from compare_ml_latency_filter import above_upper_bound
from evaluate_ml_volume_intervals import fetch_records, ms
from run_ml_volume_intervals import wait_finished
from setup_ml import call


BASE = Path.home() / ".local/state/loganalyzer/ml"
DATA = BASE / "data/test-latency-v1"
STEP = 300_000


def expected_count(indices, query, end):
    return call(
        "/" + ",".join(indices) + "/_count",
        {"query": {"bool": {"filter": [
            query,
            {"range": {"@timestamp": {
                "gte": "2026-11-01T00:00:00Z",
                "lt": end,
            }}},
        ]}}},
        "POST",
    )["count"]


def main():
    if call("/").get("cluster_name") != "loganalyzer-ml":
        raise RuntimeError("Cluster différent du laboratoire.")

    manifest = json.loads(
        (DATA / "test-latency-manifest.json").read_text(encoding="utf-8")
    )
    plan = json.loads(
        (DATA / "test-latency-truth.json").read_text(encoding="utf-8")
    )
    frozen = (DATA / "frozen-alert-policy.json").read_bytes()
    current = Path(
        "elasticsearch/ml/latency-alert-policy.json"
    ).read_bytes()
    if (
        hashlib.sha256(frozen).hexdigest()
        != manifest["alert_policy_sha256"]
        or current != frozen
    ):
        raise RuntimeError("La politique diffère de celle fixée avant test.")
    policy = json.loads(frozen)

    durations = defaultdict(list)
    with (DATA / "test-latency.jsonl").open(encoding="utf-8") as source:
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

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    folder = BASE / "reports" / f"latency-test-{stamp}"
    folder.mkdir(parents=True, exist_ok=False)
    measurements = []

    for name, kind in (
        ("http-latency", "http_latency"),
        ("sql-latency", "sql_latency"),
    ):
        job_id = f"loganalyzer-{name}-5m-v1"
        feed_id = f"datafeed-{job_id}"
        feed = json.loads(
            Path(f"elasticsearch/ml/datafeeds/{name}-5m.json").read_text()
        )
        previous_indices = [
            "loganalyzer-logs-ml-train-v1",
            "loganalyzer-logs-ml-validation-v1",
        ]
        indices = previous_indices + [
            "loganalyzer-logs-ml-test-latency-v1"
        ]
        previous_count = expected_count(
            previous_indices, feed["query"], plan["start_inclusive"]
        )
        total = expected_count(
            indices, feed["query"], plan["end_exclusive"]
        )
        stats = call(f"/_ml/anomaly_detectors/{job_id}/_stats")
        job = stats["jobs"][0]
        count = job["data_counts"]["processed_record_count"]

        if job["state"] != "closed":
            raise RuntimeError(f"Job encore actif : {job_id}")

        if count == previous_count:
            (folder / f"{name}-before-test.json").write_text(
                json.dumps(stats, indent=2) + "\n", encoding="utf-8"
            )
            updated = call(
                f"/_ml/datafeeds/{feed_id}/_update",
                {"indices": indices},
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
            stats = wait_finished(job_id, total)
        elif count != total:
            raise RuntimeError(f"Nombre traité inattendu : {job_id}, {count}")

        records = fetch_records(
            job_id, plan["start_inclusive"], plan["end_exclusive"]
        )
        for filename, value in (
            (f"{name}-records.json", records),
            (f"{name}-stats.json", stats),
        ):
            (folder / filename).write_text(
                json.dumps(value, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )

        incidents = [
            row for row in plan["incidents"] if row["kind"] == kind
        ]
        keys = {}
        for incident in incidents:
            keys[incident["id"]] = {
                (incident["service"], bucket)
                for bucket in range(
                    ms(incident["start"]), ms(incident["end"]), STEP
                )
                if (name, incident["service"], bucket) in durations
            }

        all_expected = set().union(*keys.values())
        important_expected = set().union(*[
            keys[row["id"]] for row in incidents
            if row["expected_important_notification"]
        ])
        moderate_expected = all_expected - important_expected

        candidates = [
            record for record in records
            if record["record_score"] >= policy["score_threshold"]
        ]

        for mode in ("score seul", "score et bornes", "notification importante"):
            selected = []
            for record in candidates:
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
                        raise RuntimeError("Données sources introuvables.")
                    limit = policy["mean_duration_must_exceed_ms"][name]
                    if sum(values) / len(values) <= limit:
                        continue
                selected.append(record)

            detected = {
                (record["partition_field_value"], record["timestamp"])
                for record in selected
            }
            expected = (
                important_expected
                if mode == "notification importante" else all_expected
            )
            correct = len(detected & expected)
            missed = len(expected - detected)
            extra = len(detected - expected)
            precision = correct / len(detected) if detected else None
            recall = correct / len(expected) if expected else None

            details = []
            for incident in incidents:
                observable = keys[incident["id"]]
                found = detected & observable
                details.append({
                    "incident": incident["id"],
                    "important": incident["expected_important_notification"],
                    "observable_intervals": len(observable),
                    "flagged_intervals": len(found),
                })

            measurements.append({
                "analysis": name,
                "policy": mode,
                "correct": correct,
                "missed_observable_intervals": missed,
                "outside_expected_intervals": extra,
                "precision": precision,
                "recall": recall,
                "details": details,
            })
            print(f"\n{name} — {mode}")
            print(
                f"{correct}/{len(expected)} corrects, "
                f"{missed} manqués, {extra} hors périodes attendues"
            )
            precision_text = (
                f"{precision:.1%}" if precision is not None else "N/D"
            )
            recall_text = f"{recall:.1%}" if recall is not None else "N/D"
            print(f"Précision={precision_text}, rappel={recall_text}")

            if mode == "notification importante":
                print(
                    "Intervalles modérés retenus comme importants : "
                    f"{len(detected & moderate_expected)}"
                )
            for detail in details:
                print(
                    f"  {detail['incident']} : "
                    f"{detail['flagged_intervals']}/"
                    f"{detail['observable_intervals']} intervalles"
                )

    for filename, value in (
        ("metrics.json", measurements),
        ("test-plan.json", plan),
        ("frozen-alert-policy.json", policy),
    ):
        (folder / filename).write_text(
            json.dumps(value, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    print(f"\nPreuves enregistrées : {folder}")
    print("Aucune notification externe envoyée.")


if __name__ == "__main__":
    main()
