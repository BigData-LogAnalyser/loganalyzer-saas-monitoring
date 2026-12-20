"""Préparer puis envoyer un petit lot historique au worker NLP du staging."""
import argparse
from copy import deepcopy
from datetime import datetime
import hashlib
import json
import re
from urllib.error import HTTPError
from urllib.parse import quote

import nlp_request_worker as worker


def fingerprint(source):
    source = worker.without_search_fields(deepcopy(source))
    source.setdefault("loganalyzer", {}).pop("nlp", None)
    encoded = json.dumps(
        source, ensure_ascii=False, sort_keys=True,
        separators=(",", ":"), allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def read_document(index, identifier):
    key = quote(identifier, safe="")
    return worker.call(f"/{index}/_doc/{key}")["_source"]


def eligible(source, cutoff):
    message = source.get("message")
    metadata = source.get("loganalyzer", {})
    if metadata.get("nlp"):
        return False
    if not metadata.get("upload_id"):
        return False
    if not isinstance(message, str) or not message.strip():
        return False
    ingested = source.get("event", {}).get("ingested")
    if not isinstance(ingested, str):
        return False
    moment = datetime.fromisoformat(ingested.replace("Z", "+00:00"))
    if moment.utcoffset() is None:
        raise ValueError("Date d’ingestion sans fuseau.")
    return moment < cutoff


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def run(index, limit, apply=False):
    if worker.EXPECTED_CLUSTER != "loganalyzer-staging":
        raise RuntimeError("Ce programme exige le staging.")
    if not re.fullmatch(r"loganalyzer-logs-\d{4}\.\d{2}\.\d{2}", index):
        raise ValueError("Un index de logs daté précis est requis.")
    if type(limit) is not int or not 1 <= limit <= 20:
        raise ValueError("Limite autorisée : entre 1 et 20.")

    worker.verify_request_target(index)
    activation = json.loads(
        (worker.RUN_DIR / "auto-imports-start.json").read_text(encoding="utf-8")
    )
    if activation.get("cluster") != worker.EXPECTED_CLUSTER:
        raise RuntimeError("Activation associée à un autre cluster.")
    cutoff = datetime.fromisoformat(activation["start"].replace("Z", "+00:00"))
    if cutoff.utcoffset() is None:
        raise ValueError("Date d’activation sans fuseau.")

    path = worker.RUN_DIR / "nlp-batches" / f"{index}.json"
    if not path.exists():
        if apply:
            raise RuntimeError("Préparez le plan sans --apply auparavant.")
        response = worker.call(
            f"/{index}/_search?allow_partial_search_results=false",
            {
                "size": limit, "sort": ["_doc"],
                "query": {"bool": {
                    "filter": [
                        {"exists": {"field": "message"}},
                        {"exists": {"field": "loganalyzer.upload_id"}},
                        {"range": {"event.ingested": {
                            "lt": activation["start"],
                        }}},
                    ],
                    "must_not": [
                        {"exists": {"field": "loganalyzer.nlp.policy_id"}},
                    ],
                }},
            }, "POST",
        )
        if response.get("timed_out") or response.get("_shards", {}).get("failed", 0):
            raise RuntimeError("Sélection Elasticsearch incomplète.")
        rows = [
            {
                "id": hit["_id"],
                "source_sha256": fingerprint(hit["_source"]),
                "message": hit["_source"]["message"],
            }
            for hit in response["hits"]["hits"]
            if eligible(hit["_source"], cutoff)
        ]
        if not rows:
            print("Aucun log historique éligible. Aucun plan créé.")
            return
        save(path, {
            "cluster": worker.EXPECTED_CLUSTER, "index": index,
            "activation": activation["start"], "created_at": worker.now(),
            "documents": rows,
        })

    plan = json.loads(path.read_text(encoding="utf-8"))
    if (
        plan.get("cluster") != worker.EXPECTED_CLUSTER
        or plan.get("index") != index
        or plan.get("activation") != activation["start"]
    ):
        raise RuntimeError("Plan incompatible avec ce périmètre.")
    rows = plan["documents"]
    if not 1 <= len(rows) <= limit:
        raise RuntimeError("Taille du plan incompatible avec la limite.")
    if any(
        not isinstance(row.get("id"), str)
        or not row["id"]
        or len(row["id"]) > 200
        or not re.fullmatch(r"[0-9a-f]{64}", row.get("source_sha256", ""))
        for row in rows
    ):
        raise RuntimeError("Identifiant ou empreinte incorrect dans le plan.")
    if len({row["id"] for row in rows}) != len(rows):
        raise RuntimeError("Identifiants dupliqués.")

    print("Plan :", path)
    for row in rows:
        print(row["id"], "—", row.get("message", ""))
    if not apply:
        print("APERÇU : aucune demande créée, aucun log modifié.")
        return

    # Vérifier toutes les sources avant de commencer à créer les demandes.
    pending = []
    for row in rows:
        source = read_document(index, row["id"])
        if fingerprint(source) != row["source_sha256"]:
            raise RuntimeError("Source modifiée : " + row["id"])
        if eligible(source, cutoff):
            pending.append(row)

    worker.ensure_queue()
    results = []
    for row in pending:
        # Une analyse peut avoir terminé depuis la première vérification.
        source = read_document(index, row["id"])
        if fingerprint(source) != row["source_sha256"]:
            raise RuntimeError("Source modifiée : " + row["id"])
        if not eligible(source, cutoff):
            results.append({"id": row["id"], "status": "already_analyzed"})
            continue
        key = hashlib.sha256((index + "\0" + row["id"]).encode()).hexdigest()
        job = {
            "status": "queued", "target_index": index,
            "log_id": row["id"], "requested_at": worker.now(),
        }
        try:
            worker.call(
                f"/{worker.QUEUE}/_create/{key}?refresh=wait_for", job, "PUT",
            )
            status = "queued"
        except HTTPError as error:
            if error.code != 409:
                raise
            status = "request_exists"
        results.append({"id": row["id"], "status": status})
        print(row["id"], "—", status, flush=True)
        save(path.with_suffix(".result.json"), {
            "cluster": worker.EXPECTED_CLUSTER, "index": index,
            "updated_at": worker.now(), "results": results,
        })
    print("Demandes transmises ou déjà présentes :", len(results))
    print("Les analyses sont réalisées par le worker existant.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--index", required=True)
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    run(args.index, args.limit, args.apply)


if __name__ == "__main__":
    main()
