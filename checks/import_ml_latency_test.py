"""Contrôler et indexer le corpus de test de lenteur."""

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from urllib.error import HTTPError

from import_ml import send_batch
from setup_ml import call
from verify_ml_normalization import verify


BASE = Path.home() / ".local/state/loganalyzer/ml"
FOLDER = BASE / "normalization/test-latency-v1"
INDEX = "loganalyzer-logs-ml-test-latency-v1"


def main():
    if call("/").get("cluster_name") != "loganalyzer-ml":
        raise RuntimeError("Cluster différent du laboratoire.")

    try:
        call(f"/{INDEX}")
    except HTTPError as error:
        if error.code != 404:
            raise
    else:
        raise RuntimeError("Index de test déjà présent : import arrêté.")

    manifest = json.loads(
        (BASE / "data/test-latency-v1/test-latency-manifest.json").read_text(
            encoding="utf-8"
        )
    )
    target = FOLDER / "test-latency-ecs.jsonl"
    partial = FOLDER / "test-latency-ecs.partial"
    if target.exists():
        raise RuntimeError("Fichier ECS déjà présent : vérifier l'état précédent.")

    count = 0
    technical = 0
    digest = hashlib.sha256()

    with (
        (FOLDER / "input.jsonl").open(encoding="utf-8") as inputs,
        (FOLDER / "output.log").open(encoding="utf-8") as results,
        partial.open("xb") as output,
    ):
        for line in results:
            if not line.strip():
                continue
            try:
                document = json.loads(line)
            except json.JSONDecodeError:
                technical += 1
                continue

            original = next(inputs, None)
            if original is None or not isinstance(document, dict):
                raise ValueError("Sortie Logstash inattendue.")

            envelope = json.loads(original)
            if envelope["context"]["upload_id"] != "ml-test-latency-v1":
                raise ValueError("Identifiant du corpus incorrect.")

            verify(envelope, document)
            count += 1
            encoded = (
                json.dumps(document, ensure_ascii=False) + "\n"
            ).encode("utf-8")
            output.write(encoded)
            digest.update(encoded)

        if next(inputs, None) is not None or count != manifest["events"]:
            raise ValueError("Nombre de documents incorrect.")

    partial.rename(target)
    print(f"Documents ECS contrôlés : {count}", flush=True)

    created = call(f"/{INDEX}?wait_for_active_shards=1", {}, "PUT")
    if not created.get("acknowledged"):
        raise RuntimeError("Création de l'index non confirmée.")

    mapping = call(f"/{INDEX}/_mapping")[INDEX]["mappings"]
    properties = mapping["properties"]
    if (
        mapping.get("dynamic") != "strict"
        or properties["service"]["properties"]["name"]["type"] != "keyword"
        or properties["event"]["properties"]["duration"]["type"] != "long"
        or properties["@timestamp"]["type"] != "date"
    ):
        raise RuntimeError("Types des champs incorrects.")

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
    if actual != count:
        raise RuntimeError("Nombre de documents indexés incorrect.")

    report = {
        "index": INDEX,
        "documents": actual,
        "technical_lines": technical,
        "ecs_sha256": digest.hexdigest(),
        "raw_source_sha256": manifest["sha256"],
        "verified_at": datetime.now(timezone.utc).isoformat(),
    }
    (FOLDER / "indexing-report.json").write_text(
        json.dumps(report, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"OK — {INDEX} : {actual} documents")
    print("Rapport enregistré : indexing-report.json")


if __name__ == "__main__":
    try:
        main()
    except HTTPError as error:
        raise SystemExit(
            f"HTTP {error.code} : "
            f"{error.read().decode('utf-8', errors='replace')}"
        )
