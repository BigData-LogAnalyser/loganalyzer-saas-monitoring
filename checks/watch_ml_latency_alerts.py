"""Surveiller les anomalies récentes de lenteur du laboratoire ML."""
import argparse
from collections import Counter
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from ml.latency_alert import evaluate_current_latency  # noqa: E402
from ml.forecast_notification import send_local_warning  # noqa: E402
from setup_ml import call  # noqa: E402


JOBS = (
    "loganalyzer-http-latency-5m-v1",
    "loganalyzer-sql-latency-5m-v1",
)
STATE = Path.home() / ".local/state/loganalyzer/ml/notifications"


def run_once(args):
    if call("/").get("cluster_name") != "loganalyzer-ml":
        raise RuntimeError("Le laboratoire ML est requis.")

    policy = json.loads(
        (ROOT / "elasticsearch/ml/latency-alert-policy.json")
        .read_text(encoding="utf-8")
    )
    now = datetime.now(timezone.utc)
    now_ms = now.timestamp() * 1000
    counts = Counter()

    for job in JOBS:
        offset = 0
        while True:
            response = call(
                f"/_ml/anomaly_detectors/{job}/results/records",
                {
                    "exclude_interim": True,
                    "start": str(int(now_ms - 900000)),
                    "record_score": policy["score_threshold"],
                    "sort": "timestamp",
                    "desc": False,
                    "page": {"from": offset, "size": 500},
                },
                "POST",
            )
            records = response.get("records", [])
            for record in records:
                counts["examined"] += 1
                alert = evaluate_current_latency(record, policy, now_ms)
                if alert["status"] != "warning":
                    counts[alert["status"]] += 1
                    continue

                counts["eligible"] += 1
                if not args.apply:
                    counts["preview_only"] += 1
                    continue

                delivery = send_local_warning(
                    alert,
                    args.endpoint,
                    STATE / "latency.sqlite",
                    cooldown_seconds=args.cooldown,
                    incident_key=job + ":" + alert["service"],
                )
                counts[delivery["status"]] += 1
                if delivery["status"] in {"failed", "uncertain"}:
                    raise RuntimeError(
                        "Notification " + delivery["status"]
                        + " ; consulter le récepteur et le journal."
                    )

            offset += len(records)
            if offset >= response["count"]:
                break
            if not records or offset >= 10000:
                raise RuntimeError("Lecture des résultats ML incomplète.")

    report = {
        "checked_at": now.isoformat(),
        "environment": "laboratoire-ml",
        "mode": "local_delivery" if args.apply else "preview",
        "cooldown_seconds": args.cooldown,
        "counts": dict(counts),
    }
    STATE.mkdir(parents=True, exist_ok=True)
    temporary = STATE / "latency-watch-latest.json.tmp"
    temporary.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    temporary.replace(STATE / "latency-watch-latest.json")
    print(json.dumps(report, ensure_ascii=False, indent=2), flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--endpoint")
    parser.add_argument("--watch", type=int, default=0)
    parser.add_argument("--cooldown", type=int, default=900)
    args = parser.parse_args()
    if args.apply and not args.endpoint:
        parser.error("--apply nécessite un récepteur HTTP local --endpoint.")
    if args.watch and args.watch < 30:
        parser.error("--watch doit être supérieur ou égal à 30 secondes.")
    if args.cooldown <= 0:
        parser.error("--cooldown doit être positif.")

    try:
        while True:
            run_once(args)
            if not args.watch:
                return
            time.sleep(args.watch)
    except KeyboardInterrupt:
        print("\nSurveillance arrêtée ; journal conservé.")


if __name__ == "__main__":
    main()
