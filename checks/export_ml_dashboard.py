"""Exporter les résultats ML du laboratoire et leur provenance."""
from datetime import datetime, timezone
import json
from pathlib import Path
from urllib.parse import quote
from urllib.request import Request, urlopen


BASE = "http://127.0.0.1:49200"
ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "app/static/ml/anomalies.json"


def call(endpoint, payload=None):
    data = None if payload is None else json.dumps(payload).encode()
    request = Request(
        BASE + endpoint,
        data=data,
        headers={"Content-Type": "application/json"},
        method="GET" if data is None else "POST",
    )
    with urlopen(request, timeout=30) as response:
        return json.load(response)


def main():
    if call("/").get("cluster_name") != "loganalyzer-ml":
        raise SystemExit("Le laboratoire ML est requis.")

    feeds = call("/_ml/datafeeds/_all").get("datafeeds", [])
    jobs = call("/_ml/anomaly_detectors/_all").get("jobs", [])
    exported = []

    for job in jobs:
        identifier = job["job_id"]
        if not identifier.startswith("loganalyzer-"):
            continue

        records = []
        expected = None
        while True:
            page = call(
                "/_ml/anomaly_detectors/"
                + quote(identifier, safe="")
                + "/results/records",
                {
                    "exclude_interim": True,
                    "record_score": 0,
                    "sort": "timestamp",
                    "desc": False,
                    "page": {"from": len(records), "size": 500},
                },
            )
            count = page["count"]
            if expected is None:
                expected = count
            elif count != expected:
                raise RuntimeError("Résultats modifiés pendant la lecture.")

            batch = page.get("records", [])
            records.extend(batch)
            if len(records) >= expected:
                break
            if not batch:
                raise RuntimeError("Pagination incomplète.")
            if len(records) >= 10000:
                raise RuntimeError("Plus de 10000 résultats : export à adapter.")

        if len(records) != expected:
            raise RuntimeError("Nombre de résultats incohérent.")

        exported.append({
            "job_id": identifier,
            "description": job.get("description", ""),
            "analysis_config": job["analysis_config"],
            "datafeeds": [
                feed for feed in feeds if feed.get("job_id") == identifier
            ],
            "records": records,
            "record_count": len(records),
        })
        print(identifier, ":", len(records), "résultat(s)")

    if not exported:
        raise RuntimeError("Aucun job LogAnalyzer trouvé.")

    report = {
        "environment": "laboratoire-ml",
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "mode": "historical_snapshot",
        "limitations": [
            "Instantané historique ; aucune surveillance en direct.",
            "Un score élevé ne prouve pas une cause ni une panne.",
            "Les résultats HTTP expérimentaux gardent leurs limites.",
            "Les jobs sont lus successivement, sans instantané global atomique.",
        ],
        "jobs": exported,
    }
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    temporary = OUTPUT.with_suffix(".json.tmp")
    temporary.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    temporary.replace(OUTPUT)
    print("Export créé :", OUTPUT)


if __name__ == "__main__":
    main()
