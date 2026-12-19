"""Comparer les taux HTTP calculés par Elasticsearch aux logs sources."""

from collections import Counter
from datetime import datetime, timezone
import json
from pathlib import Path

from setup_ml import call


BASE = Path.home() / ".local/state/loganalyzer/ml"
REPORT = BASE / "reports/http-errors-validation-20261216T140904984325Z"


def ms(value):
    return int(
        datetime.fromisoformat(
            value.replace("Z", "+00:00")
        ).timestamp() * 1000
    )


def main():
    if call("/").get("cluster_name") != "loganalyzer-ml":
        raise RuntimeError("Cluster différent du laboratoire.")

    feed = json.loads(
        Path("elasticsearch/ml/datafeeds/http-error-rate-5m.json").read_text()
    )
    start = "2026-11-18T10:00:00Z"
    end = "2026-11-18T12:00:00Z"
    counts = Counter()
    errors = Counter()

    with (
        BASE / "data/validation-v1/validation.jsonl"
    ).open(encoding="utf-8") as source:
        for line in source:
            event = json.loads(line)
            if (
                event["event_type"] == "http"
                and event["service"] == "report-service"
                and ms(start) <= ms(event["timestamp"]) < ms(end)
            ):
                bucket = ms(event["timestamp"]) // 300_000 * 300_000
                counts[bucket] += 1
                errors[bucket] += 500 <= event["status_code"] <= 599

    result = call(
        "/loganalyzer-logs-ml-validation-v1/_search",
        {
            "size": 0,
            "runtime_mappings": feed["runtime_mappings"],
            "query": {"bool": {"filter": [
                feed["query"],
                {"term": {"service.name": "report-service"}},
                {"range": {"@timestamp": {"gte": start, "lt": end}}},
            ]}},
            "aggs": {
                "intervals": {
                    "date_histogram": {
                        "field": "@timestamp",
                        "fixed_interval": "5m",
                        "min_doc_count": 0,
                    },
                    "aggs": {
                        "error_rate": {"avg": {"field": "ml_http_error"}},
                        "errors": {"sum": {"field": "ml_http_error"}},
                    },
                }
            },
        },
        "POST",
    )

    buckets = result["aggregations"]["intervals"]["buckets"]
    if len(buckets) != 24:
        raise RuntimeError(f"Nombre d'intervalles inattendu : {len(buckets)}")

    for bucket in buckets:
        timestamp = bucket["key"]
        if (
            bucket["doc_count"] != counts[timestamp]
            or bucket["errors"]["value"] != errors[timestamp]
        ):
            raise RuntimeError("Écart entre Elasticsearch et les sources.")

        expected_rate = (
            errors[timestamp] / counts[timestamp]
            if counts[timestamp] else None
        )
        actual_rate = bucket["error_rate"]["value"]
        if expected_rate is None:
            if actual_rate is not None:
                raise RuntimeError("Taux calculé sans requête.")
        elif actual_rate is None or abs(actual_rate - expected_rate) > 1e-9:
            raise RuntimeError("Taux Elasticsearch incorrect.")

        date = datetime.fromtimestamp(
            timestamp / 1000, timezone.utc
        ).strftime("%H:%M")
        rate_text = (
            f"{actual_rate:.1%}" if actual_rate is not None else "non mesurable"
        )
        print(
            f"{date} UTC : {errors[timestamp]}/{counts[timestamp]} "
            f"requêtes en erreur — {rate_text}"
        )

    stats = call(
        "/_ml/anomaly_detectors/loganalyzer-http-error-rate-5m-v1/_stats"
    )
    (REPORT / "rate-calculation-check.json").write_text(
        json.dumps({
            "source_requests": sum(counts.values()),
            "source_errors": sum(errors.values()),
            "elasticsearch_result": result,
            "job_stats": stats,
        }, indent=2) + "\n",
        encoding="utf-8",
    )
    print("\nCalcul des taux conforme aux événements sources.")
    print(
        f"Total de l'incident : {sum(errors.values())}/"
        f"{sum(counts.values())} requêtes en erreur."
    )
    print("Compteurs ML :", stats["jobs"][0]["data_counts"])


if __name__ == "__main__":
    main()
