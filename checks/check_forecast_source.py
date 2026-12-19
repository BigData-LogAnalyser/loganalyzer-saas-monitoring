"""Vérifier l’historique HTTP récent d’un service dans le laboratoire."""
import argparse
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import re

from setup_ml import call


ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--service", required=True)
    args = parser.parse_args()
    if not re.fullmatch(r"[a-z][a-z0-9-]{0,63}", args.service):
        parser.error("Nom de service invalide.")

    if call("/").get("cluster_name") != "loganalyzer-ml":
        raise SystemExit("Le laboratoire ML est requis.")

    now = datetime.now(timezone.utc)
    end = now.replace(minute=0, second=0, microsecond=0)
    start = end - timedelta(hours=168)

    # Seuls les index datés sont retenus, pas les corpus ml-train/ml-test.
    dates = [
        (start + timedelta(days=offset)).strftime("%Y.%m.%d")
        for offset in range(8)
    ]
    indices = ",".join("loganalyzer-logs-" + day for day in dates)
    response = call(
        "/" + indices
        + "/_search?ignore_unavailable=true&allow_no_indices=true",
        {
            "size": 0,
            "query": {"bool": {"filter": [
                {"term": {"event.dataset": "saas.http"}},
                {"term": {"service.name": args.service}},
                {"range": {"@timestamp": {
                    "gte": start.isoformat(), "lt": end.isoformat(),
                }}},
                {"exists": {"field": "http.response.status_code"}},
            ]}},
            "aggs": {"hours": {
                "date_histogram": {
                    "field": "@timestamp",
                    "fixed_interval": "1h",
                    "min_doc_count": 0,
                    "extended_bounds": {
                        "min": int(start.timestamp() * 1000),
                        "max": int(end.timestamp() * 1000) - 1,
                    },
                },
                "aggs": {"errors": {"filter": {"range": {
                    "http.response.status_code": {"gte": 500, "lt": 600},
                }}}},
            }},
        },
        "POST",
    )
    if response.get("timed_out") or response.get("_shards", {}).get("failed", 0):
        raise RuntimeError("Lecture Elasticsearch incomplète.")

    buckets = response["aggregations"]["hours"]["buckets"]
    rows = [
        {
            "timestamp": row["key"],
            "requests": row["doc_count"],
            "errors_5xx": row["errors"]["doc_count"],
        }
        for row in buckets
    ]
    missing = sum(row["requests"] == 0 for row in rows)
    has_history = len(rows) == 168 and missing == 0
    report = {
        "service": args.service,
        "checked_at": now.isoformat(),
        "start": start.isoformat(),
        "end_exclusive": end.isoformat(),
        "hours": len(rows),
        "hours_without_requests": missing,
        "status": "collection_to_verify" if has_history else "insufficient_history",
        "message": (
            "Historique présent ; vérifier la collecte et adapter le modèle "
            "à ce service avant d’activer la prévision."
            if has_history else
            "Historique insuffisant ou heures sans requêtes : "
            "prévision automatique non activée."
        ),
        "limitations": [
            "Une heure sans requête ne prouve pas une panne de collecte.",
            "Des requêtes chaque heure ne prouvent pas une collecte complète.",
            "Le modèle historique n’est pas encore validé sur ce service.",
        ],
        "series": rows,
    }
    output = ROOT / "docs/ml/preuves/forecast-source-readiness.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(
        {key: value for key, value in report.items() if key != "series"},
        ensure_ascii=False, indent=2,
    ))


if __name__ == "__main__":
    main()
