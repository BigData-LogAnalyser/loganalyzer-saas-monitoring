"""Contrôler, regrouper et indexer le test des erreurs HTTP."""

from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys
from urllib.error import HTTPError

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, str(ROOT / "generator"))

from validation import validate_event  # noqa: E402 - import après préparation de sys.path
from generate_ml import normal_events  # noqa: E402 - import après préparation de sys.path
from import_ml import send_batch  # noqa: E402 - import après préparation de sys.path
from setup_ml import call  # noqa: E402 - import après préparation de sys.path


BASE = Path.home() / ".local/state/loganalyzer/ml"
DATA = BASE / "data/test-http-errors-v1"
OUTPUT = BASE / "data/http-rates-v2-test"
INDEX = "loganalyzer-ml-http-rates-v2-test"
REFERENCE_INDEX = "loganalyzer-ml-http-rates-v2-train"


def date(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def ms(value):
    return int(date(value).timestamp() * 1000)


def inside(event, incident):
    return (
        event["service"] == incident["service"]
        and date(incident["start"])
        <= date(event["timestamp"])
        < date(incident["end"])
    )


def main():
    if call("/").get("cluster_name") != "loganalyzer-ml":
        raise RuntimeError("Cluster différent du laboratoire.")

    manifest = json.loads(
        (DATA / "test-http-errors-manifest.json").read_text(encoding="utf-8")
    )
    plan = json.loads(
        (DATA / "test-http-errors-truth.json").read_text(encoding="utf-8")
    )
    original_plan = (ROOT / "generator/ml/test-http-errors-plan.json").read_bytes()
    if (
        hashlib.sha256(original_plan).hexdigest() != manifest["plan_sha256"]
        or json.loads(original_plan) != plan
    ):
        raise RuntimeError("Le plan diffère de celui utilisé à la génération.")

    frozen = (DATA / "frozen-alert-policy.json").read_bytes()
    current = (
        ROOT / "elasticsearch/ml/http-error-alert-policy.json"
    ).read_bytes()
    if (
        hashlib.sha256(frozen).hexdigest() != manifest["alert_policy_sha256"]
        or current != frozen
    ):
        raise RuntimeError("La politique a changé depuis sa fixation.")
    policy = json.loads(frozen)

    try:
        call(f"/{INDEX}")
    except HTTPError as error:
        if error.code != 404:
            raise
    else:
        raise RuntimeError("Index de test déjà présent : import arrêté.")

    counts = Counter()
    errors = Counter()
    incident_counts = Counter()
    incident_errors = Counter()
    source_digest = hashlib.sha256()
    source_count = 0

    with (DATA / "test-http-errors.jsonl").open("rb") as source:
        for source_count, line in enumerate(source, start=1):
            source_digest.update(line)
            event = json.loads(line)
            if validate_event(event):
                raise RuntimeError(f"Événement invalide : {source_count}")

            for incident in plan["incidents"]:
                if inside(event, incident):
                    incident_counts[incident["id"]] += 1

            if event["event_type"] != "http":
                continue

            bucket = ms(event["timestamp"]) // 300_000 * 300_000
            key = (bucket, event["service"])
            counts[key] += 1
            failed = 500 <= event["status_code"] <= 599
            errors[key] += failed

            for incident in plan["incidents"]:
                if inside(event, incident):
                    incident_errors[incident["id"]] += failed

    if (
        source_count != manifest["events"]
        or source_digest.hexdigest() != manifest["sha256"]
        or sum(counts.values()) != manifest["families"]["http"]
    ):
        raise RuntimeError("Intégrité ou compteurs du corpus incorrects.")

    # Vérifier la multiplication du trafic sur les quatre familles.
    start = date(plan["start_inclusive"])
    end = date(plan["end_exclusive"])
    traffic = next(
        row for row in plan["incidents"] if row["kind"] == "volume_spike"
    )
    before = sum(
        inside(event, traffic)
        for event in normal_events(start, (end - start).days, plan["seed"])
    )
    after = incident_counts[traffic["id"]]
    if before == 0 or after != before * traffic["factor"]:
        raise RuntimeError("Pic de trafic non conforme au plan.")

    print(f"Pic de trafic vérifié : {before} → {after} événements.")

    for incident in plan["incidents"]:
        if incident["kind"] != "http_errors":
            continue

        keys = [
            key for key in counts
            if key[1] == incident["service"]
            and ms(incident["start"]) <= key[0] < ms(incident["end"])
        ]
        total = sum(counts[key] for key in keys)
        failed = sum(errors[key] for key in keys)
        if total == 0:
            raise RuntimeError("Incident sans requête HTTP.")

        low_volume = sum(
            counts[key] < policy["minimum_http_requests_per_5m"]
            for key in keys
        )
        print(
            f"{incident['id']} : {failed}/{total} erreurs "
            f"({failed / total:.1%}), {len(keys)} intervalles avec HTTP, "
            f"dont {low_volume} sous le minimum de requêtes"
        )

    OUTPUT.mkdir(parents=True, exist_ok=False)
    target = OUTPUT / "test.jsonl"
    digest = hashlib.sha256()

    with target.open("xb") as output:
        for (bucket, service), total in sorted(counts.items()):
            document = {
                "@timestamp": datetime.fromtimestamp(
                    bucket / 1000, timezone.utc
                ).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
                "service": {"name": service},
                "event": {
                    "id": f"http-rates-v2:test:{service}:{bucket}"
                },
                "source_corpus": "test",
                "http_request_count": total,
                "http_error_count": errors[(bucket, service)],
                "http_error_rate": errors[(bucket, service)] / total,
            }
            encoded = (
                json.dumps(document, ensure_ascii=False) + "\n"
            ).encode("utf-8")
            output.write(encoded)
            digest.update(encoded)

    mapping = call(f"/{REFERENCE_INDEX}/_mapping")[REFERENCE_INDEX]["mappings"]
    created = call(
        f"/{INDEX}?wait_for_active_shards=1",
        {
            "settings": {"number_of_shards": 1, "number_of_replicas": 0},
            "mappings": mapping,
        },
        "PUT",
    )
    if not created.get("acknowledged"):
        raise RuntimeError("Création de l'index non confirmée.")

    batch = []
    with target.open(encoding="utf-8") as source:
        for line in source:
            batch.append(json.loads(line))
            if len(batch) == 500:
                send_batch(INDEX, batch)
                batch = []
        if batch:
            send_batch(INDEX, batch)

    call(f"/{INDEX}/_refresh", method="POST")
    actual = call(f"/{INDEX}/_count")["count"]
    if actual != len(counts):
        raise RuntimeError("Nombre d'observations indexées incorrect.")

    (OUTPUT / "manifest.json").write_text(
        json.dumps({
            "index": INDEX,
            "file": target.name,
            "observations": actual,
            "http_requests": sum(counts.values()),
            "http_errors": sum(errors.values()),
            "source_sha256": source_digest.hexdigest(),
            "sha256": digest.hexdigest(),
            "policy_sha256": manifest["alert_policy_sha256"],
            "traffic_before": before,
            "traffic_after": after,
        }, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"OK — {INDEX} : {actual} observations indexées.")


if __name__ == "__main__":
    main()
