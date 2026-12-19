"""Tester le job de taux d'erreurs et sa politique de notification."""

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path

from compare_ml_latency_filter import above_upper_bound
from evaluate_ml_volume_intervals import fetch_records, ms
from run_ml_volume_intervals import wait_finished
from setup_ml import call


BASE = Path.home() / ".local/state/loganalyzer/ml"
DATA = BASE / "data/test-http-errors-v1"
RATES = BASE / "data/http-rates-v2-test"
JOB = "loganalyzer-http-error-rate-5m-v2"
FEED = f"datafeed-{JOB}"


def main():
    if call("/").get("cluster_name") != "loganalyzer-ml":
        raise RuntimeError("Cluster différent du laboratoire.")

    plan = json.loads(
        (DATA / "test-http-errors-truth.json").read_text(encoding="utf-8")
    )
    source_manifest = json.loads(
        (DATA / "test-http-errors-manifest.json").read_text(encoding="utf-8")
    )
    rates_manifest = json.loads(
        (RATES / "manifest.json").read_text(encoding="utf-8")
    )
    frozen = (DATA / "frozen-alert-policy.json").read_bytes()
    current = Path(
        "elasticsearch/ml/http-error-alert-policy.json"
    ).read_bytes()
    policy_hash = hashlib.sha256(frozen).hexdigest()
    if (
        current != frozen
        or policy_hash != source_manifest["alert_policy_sha256"]
        or policy_hash != rates_manifest["policy_sha256"]
    ):
        raise RuntimeError("La politique diffère de celle fixée avant test.")
    policy = json.loads(frozen)

    rate_file = RATES / rates_manifest["file"]
    if hashlib.sha256(rate_file.read_bytes()).hexdigest() != rates_manifest["sha256"]:
        raise RuntimeError("Empreinte des observations incorrecte.")

    observations = {}
    with rate_file.open(encoding="utf-8") as source:
        for line in source:
            row = json.loads(line)
            observations[
                (row["service"]["name"], ms(row["@timestamp"]))
            ] = row

    if len(observations) != rates_manifest["observations"]:
        raise RuntimeError("Nombre d'observations incorrect.")
    if call(
        f"/{rates_manifest['index']}/_count"
    )["count"] != len(observations):
        raise RuntimeError("Nombre d'observations indexées incorrect.")

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    folder = BASE / "reports" / f"http-errors-v2-test-{stamp}"
    folder.mkdir(parents=True, exist_ok=False)

    before_count = 17979
    expected_count = before_count + len(observations)
    stats = call(f"/_ml/anomaly_detectors/{JOB}/_stats")
    job = stats["jobs"][0]
    count = job["data_counts"]["processed_record_count"]

    if job["state"] != "closed":
        raise RuntimeError("Job encore actif : vérifier avant de poursuivre.")

    if count == before_count:
        (folder / "before-test-stats.json").write_text(
            json.dumps(stats, indent=2) + "\n", encoding="utf-8"
        )
        updated = call(
            f"/_ml/datafeeds/{FEED}/_update",
            {"indices": [
                "loganalyzer-ml-http-rates-v2-train",
                "loganalyzer-ml-http-rates-v2-validation",
                "loganalyzer-ml-http-rates-v2-test",
            ]},
            "POST",
        )
        if updated.get("datafeed_id") != FEED:
            raise RuntimeError("Modification du datafeed non confirmée.")

        if not call(
            f"/_ml/anomaly_detectors/{JOB}/_open", method="POST"
        ).get("opened"):
            raise RuntimeError("Ouverture non confirmée.")

        if not call(
            f"/_ml/datafeeds/{FEED}/_start",
            {
                "start": plan["start_inclusive"],
                "end": plan["end_exclusive"],
            },
            "POST",
        ).get("started"):
            raise RuntimeError("Démarrage non confirmé.")

        stats = wait_finished(JOB, expected_count)
    elif count != expected_count:
        raise RuntimeError(f"Nombre traité inattendu : {count}")

    records = fetch_records(
        JOB, plan["start_inclusive"], plan["end_exclusive"]
    )
    incident_keys = {}
    for incident in plan["incidents"]:
        if incident["kind"] == "http_errors":
            incident_keys[incident["id"]] = {
                (incident["service"], bucket)
                for bucket in range(
                    ms(incident["start"]), ms(incident["end"]), 300_000
                )
                if (incident["service"], bucket) in observations
            }

    expected = set().union(*incident_keys.values())
    sufficient = {
        key for key in expected
        if observations[key]["http_request_count"]
        >= policy["minimum_http_requests_per_5m"]
    }

    traffic = next(
        row for row in plan["incidents"] if row["kind"] == "volume_spike"
    )
    traffic_keys = {
        (traffic["service"], bucket)
        for bucket in range(
            ms(traffic["start"]), ms(traffic["end"]), 300_000
        )
    }

    measurements = []
    for mode in ("score seul", "score et bornes", "politique complète"):
        detected = set()
        for record in records:
            if record["record_score"] < policy["score_threshold"]:
                continue
            if mode != "score seul" and above_upper_bound(record) is False:
                continue

            key = (record["partition_field_value"], record["timestamp"])
            if key not in observations:
                raise RuntimeError("Observation source introuvable.")
            if (
                mode == "politique complète"
                and observations[key]["http_request_count"]
                < policy["minimum_http_requests_per_5m"]
            ):
                continue
            detected.add(key)

        correct = len(detected & expected)
        missed = len(expected - detected)
        extra = len(detected - expected)
        precision = correct / len(detected) if detected else None
        recall = correct / len(expected)
        details = []

        print(f"\nMéthode : {mode}")
        print(
            f"{correct}/{len(expected)} corrects, "
            f"{missed} manqués, {extra} hors incident"
        )
        precision_text = (
            f"{precision:.1%}" if precision is not None else "N/D"
        )
        print(f"Précision={precision_text}, rappel global={recall:.1%}")
        print(
            "Signalements pendant le pic de trafic témoin : "
            f"{len(detected & traffic_keys)}"
        )

        for identifier, keys in incident_keys.items():
            found = detected & keys
            eligible = keys & sufficient
            first = min((key[1] for key in found), default=None)
            delay = (
                (first - min(key[1] for key in keys)) / 60000
                if first is not None else None
            )
            detail = {
                "incident": identifier,
                "observable_intervals": len(keys),
                "sufficient_traffic_intervals": len(eligible),
                "flagged_intervals": len(found),
                "first_flag_bucket_delay_minutes": delay,
            }
            details.append(detail)
            print(
                f"  {identifier} : {len(found)}/{len(keys)} signalés ; "
                f"{len(eligible)} avec au moins 5 requêtes ; "
                f"décalage={delay} min"
            )

        measurements.append({
            "policy": mode,
            "correct": correct,
            "missed": missed,
            "outside_incidents": extra,
            "precision": precision,
            "global_recall": recall,
            "sufficient_traffic_expected": len(sufficient),
            "sufficient_traffic_flagged": len(detected & sufficient),
            "traffic_control_flags": len(detected & traffic_keys),
            "details": details,
        })

    for filename, value in (
        ("records.json", records),
        ("job-stats.json", stats),
        ("metrics.json", measurements),
        ("frozen-alert-policy.json", policy),
        ("test-plan.json", plan),
    ):
        (folder / filename).write_text(
            json.dumps(value, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    print(f"\nPreuves enregistrées : {folder}")
    print("Aucune notification externe envoyée.")
    print("Les décalages concernent le début des intervalles signalés.")


if __name__ == "__main__":
    main()
