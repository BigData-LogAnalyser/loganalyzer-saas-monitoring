"""Rejouer une anomalie historique vers un récepteur HTTP local temporaire."""
from copy import deepcopy
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import threading

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from ml.latency_alert import evaluate_latency  # noqa: E402
from ml.forecast_notification import send_local_warning  # noqa: E402


def main():
    catalog = json.loads(
        (ROOT / "app/static/ml/anomalies.json").read_text(encoding="utf-8")
    )
    policy = json.loads(
        (ROOT / "elasticsearch/ml/latency-alert-policy.json").read_text(encoding="utf-8")
    )
    candidates = [
        evaluate_latency(record, policy)
        for job in catalog["jobs"]
        for record in job["records"]
    ]
    eligible = [item for item in candidates if item["status"] == "warning"]
    if not eligible:
        raise RuntimeError("Aucune anomalie ne satisfait la politique.")

    alert = max(eligible, key=lambda item: item["score"])
    alert = {
        **alert,
        "id": "historical-test:" + alert["id"],
        "test": True,
        "mode": "historical_replay",
    }

    received = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            received.append(json.loads(
                self.rfile.read(int(self.headers["Content-Length"]))
            ))
            self.send_response(204)
            self.end_headers()

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with TemporaryDirectory(prefix="loganalyzer-latency-test-") as folder:
            endpoint = f"http://127.0.0.1:{server.server_port}/alerts"
            journal = Path(folder) / "deliveries.sqlite"
            first = send_local_warning(alert, endpoint, journal)
            second = send_local_warning(alert, endpoint, journal)
            if (
                first["status"] != "delivered"
                or second["status"] != "already_recorded"
                or received != [alert]
            ):
                raise RuntimeError("Réception ou protection contre les doublons incorrecte.")

            quiet = deepcopy(alert)
            quiet.update(id="normal-test", status="normal")
            if send_local_warning(quiet, endpoint, journal)["status"] != "not_sent":
                raise RuntimeError("Une absence d’alerte a déclenché un envoi.")

            report = {
                "checked_at": datetime.now(timezone.utc).isoformat(),
                "mode": "historical_replay_local_only",
                "alert": alert,
                "delivery": first,
                "repeat": second,
                "received_count": len(received),
                "validated": True,
            }
            output = ROOT / "docs/ml/preuves/latency-notification-local.json"
            output.write_text(
                json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            print("Service :", alert["service"])
            print("Score :", round(alert["score"], 2))
            print("Temps moyen :", round(alert["observed_ms"], 2), "ms")
            print("VALIDÉ : anomalie → politique → notification locale reçue.")
            print("VALIDÉ : répétition bloquée ; un seul message reçu.")
            print("Preuve enregistrée :", output)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)


if __name__ == "__main__":
    main()
