"""Ajouter les groupes aux documents des deux index de démonstration."""

from datetime import datetime, timezone
import json
from pathlib import Path
import sys
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "checks"))

from ml.recurrence import group_document  # noqa: E402 - import après préparation de sys.path
from setup_ml import call  # noqa: E402 - import après préparation de sys.path


TARGETS = {
    "loganalyzer-logs-2099.01.01": "scrum39-nlp-demo",
    "loganalyzer-logs-2099.01.02": "scrum39-nlp-auto-demo",
}


def main():
    if call("/").get("cluster_name") != "loganalyzer-ml":
        raise SystemExit("Cluster différent du laboratoire : arrêt.")

    fragment = json.loads(
        (ROOT / "elasticsearch/ml/nlp-mapping.json")
        .read_text(encoding="utf-8")
    )
    group_mapping = (
        fragment["properties"]["loganalyzer"]["properties"]
        ["nlp"]["properties"]["group"]
    )

    # Vérifier tous les index avant de commencer les écritures.
    for index, purpose in TARGETS.items():
        mapping = call(f"/{index}/_mapping")[index]["mappings"]
        if mapping.get("_meta", {}).get("purpose") != purpose:
            raise SystemExit(f"Index inattendu : {index}")

    records = []
    for index in TARGETS:
        response = call(f"/{index}/_mapping", {
            "properties": {
                "loganalyzer": {
                    "properties": {
                        "nlp": {
                            "properties": {"group": group_mapping}
                        }
                    }
                }
            }
        }, "PUT")
        if not response.get("acknowledged"):
            raise SystemExit("Ajout du mapping non confirmé.")

        response = call(f"/{index}/_search", {
            "size": 100,
            "track_total_hits": True,
            "seq_no_primary_term": True,
            "query": {"match_all": {}},
        }, "POST")
        if (
            response.get("timed_out")
            or response.get("_shards", {}).get("failed", 0)
            or response["hits"]["total"]["value"] > 100
        ):
            raise SystemExit("Lecture incomplète.")

        for hit in response["hits"]["hits"]:
            document = hit["_source"]
            nlp = document.get("loganalyzer", {}).get("nlp")
            if not isinstance(nlp, dict):
                raise SystemExit("Document sans enrichissement NLP.")

            group = group_document(document)
            identifier = quote(hit["_id"], safe="")

            if nlp.get("group") != group:
                result = call(
                    f"/{index}/_update/{identifier}"
                    f"?if_seq_no={hit['_seq_no']}"
                    f"&if_primary_term={hit['_primary_term']}"
                    "&refresh=wait_for",
                    {"doc": {"loganalyzer": {"nlp": {"group": group}}}},
                    "POST",
                )
                if result.get("result") not in {"updated", "noop"}:
                    raise SystemExit("Écriture non confirmée.")

            stored = call(f"/{index}/_doc/{identifier}")["_source"]
            expected = json.loads(json.dumps(document))
            expected["loganalyzer"]["nlp"]["group"] = group
            if stored != expected:
                raise SystemExit("Une différence inattendue a été détectée.")

            records.append({
                "index": index,
                "id": hit["_id"],
                "group_id": group["id"],
                "method": group["method"],
            })
            print(f"OK — {hit['_id']} : groupe enregistré")

    proof = ROOT / "docs/ml/preuves/nlp/recurrence-indexing.json"
    proof.write_text(
        json.dumps({
            "checked_at": datetime.now(timezone.utc).isoformat(),
            "documents": records,
            "scope": "Deux index de démonstration du laboratoire",
        }, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"\nDocuments vérifiés : {len(records)}")
    print("Messages et analyses précédentes conservés.")


if __name__ == "__main__":
    main()
