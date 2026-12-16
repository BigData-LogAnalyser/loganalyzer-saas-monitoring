"""Indexer les corpus ECS contrôlés dans le laboratoire ML."""

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from setup_ml import ES_URL, call


FOLDER = (
    Path.home()
    / ".local/state/loganalyzer/ml/normalization/full-v1"
)
INDICES = {
    "train-normal": "loganalyzer-logs-ml-train-v1",
    "validation": "loganalyzer-logs-ml-validation-v1",
}


def send_batch(index, documents):
    lines = []
    for document in documents:
        lines.append(json.dumps({
            "create": {
                "_index": index,
                "_id": document["event"]["id"],
            }
        }))
        lines.append(json.dumps(document, ensure_ascii=False))

    request = Request(
        ES_URL + "/_bulk?wait_for_active_shards=1",
        data=("\n".join(lines) + "\n").encode("utf-8"),
        headers={"Content-Type": "application/x-ndjson"},
        method="POST",
    )
    with urlopen(request, timeout=120) as response:
        result = json.load(response)

    items = result.get("items", [])
    failures = [
        item for item in items
        if item.get("create", {}).get("status") != 201
    ]
    if result.get("errors") or failures or len(items) != len(documents):
        raise RuntimeError(
            f"Lot refusé ou incomplet : {failures[:3]}"
        )


def main():
    if call("/").get("cluster_name") != "loganalyzer-ml":
        raise RuntimeError("Cluster différent du laboratoire ML.")

    reports = json.loads(
        (FOLDER / "normalization-report.json").read_text(
            encoding="utf-8"
        )
    )
    if sorted(row["corpus"] for row in reports) != sorted(INDICES):
        raise RuntimeError("Liste des corpus inattendue.")

    # Vérifier tous les fichiers et toutes les cibles avant écriture.
    for row in reports:
        expected_file = f"{row['corpus']}-ecs.jsonl"
        if row["file"] != expected_file:
            raise RuntimeError("Nom de fichier inattendu.")

        digest = hashlib.sha256()
        with (FOLDER / expected_file).open("rb") as source:
            for chunk in iter(lambda: source.read(1024 * 1024), b""):
                digest.update(chunk)
        if digest.hexdigest() != row["sha256"]:
            raise RuntimeError(f"Empreinte incorrecte : {expected_file}")

        index = INDICES[row["corpus"]]
        try:
            call(f"/{index}")
        except HTTPError as error:
            if error.code != 404:
                raise
        else:
            raise RuntimeError(
                f"Index déjà présent : {index}. "
                "Import arrêté pour conserver son contenu."
            )

    completed = []
    for row in reports:
        index = INDICES[row["corpus"]]
        created = call(
            f"/{index}?wait_for_active_shards=1", {}, "PUT"
        )
        if not created.get("acknowledged"):
            raise RuntimeError(f"Création non confirmée : {index}")

        mapping = call(f"/{index}/_mapping")[index]["mappings"]
        properties = mapping["properties"]
        if (
            properties["service"]["properties"]["name"]["type"]
            != "keyword"
            or properties["event"]["properties"]["duration"]["type"]
            != "long"
            or properties["@timestamp"]["type"] != "date"
        ):
            raise RuntimeError(f"Types des champs incorrects : {index}")

        batch = []
        sent = 0
        with (FOLDER / row["file"]).open(encoding="utf-8") as source:
            for line in source:
                batch.append(json.loads(line))
                if len(batch) == 500:
                    send_batch(index, batch)
                    sent += len(batch)
                    batch = []
            if batch:
                send_batch(index, batch)
                sent += len(batch)

        call(f"/{index}/_refresh", method="POST")
        actual = call(f"/{index}/_count")["count"]
        if actual != row["documents"] or actual != sent:
            raise RuntimeError(f"Nombre final incorrect : {index}")

        completed.append({
            "index": index,
            "documents": actual,
            "source_sha256": row["sha256"],
            "verified_at": datetime.now(timezone.utc).isoformat(),
        })
        (FOLDER / "indexing-report.json").write_text(
            json.dumps(completed, indent=2) + "\n",
            encoding="utf-8",
        )
        print(f"OK — {index} : {actual} documents", flush=True)

    print("Import des deux corpus vérifié.")


if __name__ == "__main__":
    try:
        main()
    except HTTPError as error:
        raise SystemExit(
            f"HTTP {error.code} : "
            f"{error.read().decode('utf-8', errors='replace')}"
        )
