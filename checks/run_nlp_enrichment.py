"""Enrichissement périodique limité à un index de démonstration ML."""

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys
import time
from urllib.error import HTTPError
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "checks"))

from ml.enrichment import NlpEnricher, canonical  # noqa: E402 - import après préparation de sys.path
from ml.source_document import without_search_fields  # noqa: E402 - import après préparation de sys.path
from setup_ml import call  # noqa: E402 - import après préparation de sys.path


BASE = Path.home() / ".local/state/loganalyzer/ml"
INDEX = "loganalyzer-logs-2099.01.02"


def without_nlp(document):
    result = without_search_fields(document)
    metadata = result.get("loganalyzer")
    if isinstance(metadata, dict):
        metadata.pop("nlp", None)
    return result


def verify_target():
    if call("/").get("cluster_name") != "loganalyzer-ml":
        raise SystemExit("Cluster différent du laboratoire : arrêt.")

    mapping = call(f"/{INDEX}/_mapping")[INDEX]["mappings"]
    if mapping.get("_meta", {}).get("purpose") != "scrum39-nlp-auto-demo":
        raise SystemExit("Index non identifié comme démonstration automatique.")

    settings = call(f"/{INDEX}/_settings")[INDEX]["settings"]["index"]
    if settings.get("final_pipeline") != "_none":
        raise SystemExit("Configuration de l'index de démonstration inattendue.")


def run_once(enricher, apply, log_id=None):
    verify_target()

    response = call(f"/{INDEX}/_search", {
        "size": 100,
        "track_total_hits": True,
        "seq_no_primary_term": True,
        "query": (
            {"ids": {"values": [log_id]}}
            if log_id is not None else {"match_all": {}}
        ),
    }, "POST")

    if (
        response.get("timed_out")
        or response.get("_shards", {}).get("failed", 0)
    ):
        raise RuntimeError("Lecture Elasticsearch incomplète.")
    if response["hits"]["total"]["value"] > 100:
        raise RuntimeError(
            "Cette version de démonstration est limitée à 100 documents."
        )

    if log_id is not None and not response["hits"]["hits"]:
        raise RuntimeError("Log introuvable dans l’index de démonstration.")

    counts = {
        "examined": 0,
        "already_current": 0,
        "to_analyze": 0,
        "updated": 0,
        "conflicts": 0,
    }

    for hit in response["hits"]["hits"]:
        counts["examined"] += 1
        document = hit["_source"]
        source = without_nlp(document)
        fingerprint = hashlib.sha256(canonical(source)).hexdigest()
        previous = document.get("loganalyzer", {}).get("nlp", {})

        if (
            previous.get("schema_version") == "1.0"
            and previous.get("policy_id") == enricher.policy_id
            and previous.get("model_sha256") == enricher.model_sha256
            and previous.get("source_sha256") == fingerprint
        ):
            counts["already_current"] += 1
            continue

        counts["to_analyze"] += 1
        if not apply:
            print(f"À analyser : {hit['_id']}")
            continue

        enriched = enricher.enrich(document)
        if without_nlp(enriched) != source:
            raise RuntimeError("L'enrichissement a modifié les données sources.")

        identifier = quote(hit["_id"], safe="")
        endpoint = (
            f"/{INDEX}/_update/{identifier}"
            f"?if_seq_no={hit['_seq_no']}"
            f"&if_primary_term={hit['_primary_term']}"
            "&refresh=wait_for"
        )

        try:
            result = call(endpoint, {
                "doc": {
                    "loganalyzer": {
                        "nlp": enriched["loganalyzer"]["nlp"]
                    }
                }
            }, "POST")
        except HTTPError as error:
            if error.code == 409:
                counts["conflicts"] += 1
                print(f"Document modifié simultanément : {hit['_id']}")
                continue
            raise

        if result.get("result") not in {"updated", "noop"}:
            raise RuntimeError("Écriture de l'enrichissement non confirmée.")

        stored = call(f"/{INDEX}/_doc/{identifier}")["_source"]
        if without_search_fields(stored) != without_search_fields(enriched):
            raise RuntimeError("La vérification après écriture a échoué.")

        counts["updated"] += 1
        print(f"Analysé : {hit['_id']}")

    report = {
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "index": INDEX,
        "write_enabled": apply,
        "policy_id": enricher.policy_id,
        **counts,
    }
    folder = BASE / "reports"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "nlp-auto-latest.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    print(
        f"Examinés={counts['examined']} | "
        f"Déjà à jour={counts['already_current']} | "
        f"À analyser={counts['to_analyze']} | "
        f"Mis à jour={counts['updated']} | "
        f"Conflits={counts['conflicts']}"
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--apply", action="store_true",
        help="Autoriser l'écriture des enrichissements dans l'index de démonstration",
    )
    parser.add_argument(
        "--watch", type=int, default=0,
        help="Intervalle entre passages, en secondes ; 0 = un seul passage",
    )
    parser.add_argument(
        "--log-id",
        help="Analyser uniquement cet identifiant dans l’index de démonstration",
    )
    args = parser.parse_args()
    if args.log_id is not None and (
        not args.log_id.strip() or len(args.log_id) > 200
    ):
        parser.error("--log-id doit contenir entre 1 et 200 caractères.")
    if args.watch and (args.watch < 10 or not args.apply):
        parser.error("--watch nécessite --apply et un intervalle >= 10.")

    verify_target()
    enricher = NlpEnricher(BASE)

    try:
        while True:
            run_once(enricher, args.apply, args.log_id)
            if not args.watch:
                break
            time.sleep(args.watch)
    except KeyboardInterrupt:
        print("\nSurveillance arrêtée. Documents et modèles conservés.")


if __name__ == "__main__":
    main()
