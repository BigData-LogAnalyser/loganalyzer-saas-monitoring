"""Installer les configurations Elasticsearch dans le laboratoire ML."""

import json
import os
from pathlib import Path
from urllib.request import Request, urlopen


ES_URL = os.environ.get("NLP_ELASTICSEARCH_URL", "http://127.0.0.1:49200").rstrip("/")
ROOT = Path(__file__).resolve().parents[1]


def call(path, payload=None, method="GET"):
    data = (
        None if payload is None
        else json.dumps(payload).encode("utf-8")
    )
    request = Request(
        ES_URL + path,
        data=data,
        headers={"Content-Type": "application/json"},
        method=method,
    )
    with urlopen(request, timeout=30) as response:
        return json.load(response)


def main():
    identity = call("/")
    if identity.get("cluster_name") != "loganalyzer-ml":
        raise SystemExit("Cluster différent du laboratoire ML : arrêt.")

    installations = (
        (
            "/_ingest/pipeline/loganalyzer-ingested-v1",
            "elasticsearch/pipelines/loganalyzer-ingested.json",
        ),
        (
            "/_index_template/loganalyzer-logs-v1",
            "elasticsearch/templates/loganalyzer-logs.json",
        ),
    )

    for endpoint, filename in installations:
        payload = json.loads(
            (ROOT / filename).read_text(encoding="utf-8")
        )
        if not call(endpoint, payload, "PUT").get("acknowledged"):
            raise SystemExit(f"Installation non confirmée : {endpoint}")
        print(f"Installation confirmée : {endpoint}")

    print("Configuration Elasticsearch du laboratoire prête.")


if __name__ == "__main__":
    main()
