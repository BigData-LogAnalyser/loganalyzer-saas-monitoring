"""Compter les formulations récurrentes du laboratoire, sans écriture."""

from collections import defaultdict
from datetime import datetime, timezone
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "checks"))

from ml.recurrence import group_document  # noqa: E402 - import après préparation de sys.path
from setup_ml import call  # noqa: E402 - import après préparation de sys.path


def main():
    if call("/").get("cluster_name") != "loganalyzer-ml":
        raise SystemExit("Cluster différent du laboratoire : arrêt.")

    groups = defaultdict(list)
    templates = {}
    for index in (
        "loganalyzer-logs-2099.01.01",
        "loganalyzer-logs-2099.01.02",
    ):
        response = call(f"/{index}/_search", {
            "size": 100,
            "track_total_hits": True,
            "query": {"match_all": {}},
        }, "POST")
        if (
            response.get("timed_out")
            or response.get("_shards", {}).get("failed", 0)
            or response["hits"]["total"]["value"] > 100
        ):
            raise SystemExit("Lecture incomplète ou limite dépassée.")

        for hit in response["hits"]["hits"]:
            group = group_document(hit["_source"])
            templates[group["id"]] = group["template"]
            groups[group["id"]].append({
                "index": hit["_index"],
                "id": hit["_id"],
            })

    rows = [
        {
            "group_id": identifier,
            "template": templates[identifier],
            "count": len(documents),
            "documents": documents,
        }
        for identifier, documents in groups.items()
    ]
    rows.sort(key=lambda row: (-row["count"], row["group_id"]))

    for row in rows:
        print(f"\n{row['count']} occurrence(s) : {row['template']}")
        for document in row["documents"]:
            print(f"  {document['index']} / {document['id']}")

    report = {
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "method": "entity-template-v1",
        "documents": sum(row["count"] for row in rows),
        "groups": rows,
        "limitations": [
            "Même formulation après masquage des entités.",
            "Pas de regroupement général des paraphrases.",
            "Un nouveau groupe n'est pas nécessairement un incident.",
        ],
    }
    target = ROOT / "docs/ml/preuves/nlp/recurrence-preview.json"
    target.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print("\nPreuve :", target)
    print("Aucun document Elasticsearch modifié.")


if __name__ == "__main__":
    main()
