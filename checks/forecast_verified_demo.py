"""Vérifier le corpus importé puis calculer une prévision de démonstration."""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path

from evaluate_error_forecast import canonical, predict
from setup_ml import call


ROOT = Path(__file__).resolve().parents[1]
UPLOAD_ID = "f154c5f0-46f9-412d-8014-8abcfb096ab2"


def date(timestamp):
    return datetime.fromtimestamp(
        timestamp / 1000, timezone.utc
    ).isoformat()


def main():
    if call("/").get("cluster_name") != "loganalyzer-ml":
        raise SystemExit("Le laboratoire ML est requis.")

    manifest_path = (
        Path.home() / ".local/state/loganalyzer/ml/imports/test-files"
        / "forecast-demo-20261219T01-manifest.json"
    )
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    response = call("/loganalyzer-logs-*/_search", {
        "size": 0,
        "track_total_hits": True,
        "query": {"term": {"loganalyzer.upload_id": UPLOAD_ID}},
        "aggs": {"hours": {
            "date_histogram": {
                "field": "@timestamp",
                "fixed_interval": "1h",
                "min_doc_count": 0,
            },
            "aggs": {"errors": {"filter": {"range": {
                "http.response.status_code": {"gte": 500, "lt": 600},
            }}}},
        }},
    }, "POST")

    if response.get("timed_out") or response.get("_shards", {}).get("failed", 0):
        raise RuntimeError("Lecture Elasticsearch incomplète.")

    total = response["hits"]["total"]
    series = [
        {
            "timestamp": row["key"],
            "requests": row["doc_count"],
            "errors_5xx": row["errors"]["doc_count"],
        }
        for row in response["aggregations"]["hours"]["buckets"]
    ]
    if total != {"value": manifest["expected_documents"], "relation": "eq"}:
        raise RuntimeError("Nombre de documents incorrect.")
    if len(series) != 168 or series != manifest["expected_hours"]:
        raise RuntimeError("Les valeurs horaires ne correspondent pas au corpus.")

    policy_path = ROOT / "docs/ml/preuves/forecast-v1/frozen-policy.json"
    policy_bytes = policy_path.read_bytes()
    policy = json.loads(policy_bytes)
    if policy["selected_on_validation"] != "ridge":
        raise RuntimeError("Modèle enregistré inattendu.")

    keys = [series[-1]["timestamp"] + hour * 3600000 for hour in range(1, 25)]
    values = predict(
        policy["ridge_model"],
        [row["errors_5xx"] for row in series],
        keys,
    )
    if len(values) != 24 or any(not 0 <= value < float("inf") for value in values):
        raise RuntimeError("Prévision incorrecte.")

    report = {
        "synthetic": True,
        "service": manifest["service"],
        "upload_id": UPLOAD_ID,
        "source_verified": True,
        "source_documents": total["value"],
        "source_sha256": hashlib.sha256(canonical(series)).hexdigest(),
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "forecast_start": date(keys[0]),
        "forecast_end_exclusive": date(keys[-1] + 3600000),
        "total_expected": sum(values),
        "model_validated_for_this_source": False,
        "limitations": [
            "Démonstration sur des données synthétiques.",
            "Modèle existant réutilisé sans nouvel entraînement.",
            "Qualité non mesurée sur ce nouveau service.",
            "Aucune notification externe autorisée par ce calcul.",
        ],
        "predictions": [
            {"timestamp": key, "predicted": value}
            for key, value in zip(keys, values)
        ],
    }
    output = ROOT / "docs/ml/preuves/forecast-demo-next.json"
    output.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    if policy_path.read_bytes() != policy_bytes:
        raise RuntimeError("La politique historique a changé.")

    print("VALIDÉ : 16 800 documents et 168 heures conformes.")
    print("Prévision :", report["forecast_start"], "→", report["forecast_end_exclusive"])
    print("Total estimé :", round(sum(values), 1), "erreurs")
    print("Résultat enregistré :", output)
    print("Modèle historique conservé ; prévision de démonstration uniquement.")


if __name__ == "__main__":
    main()
