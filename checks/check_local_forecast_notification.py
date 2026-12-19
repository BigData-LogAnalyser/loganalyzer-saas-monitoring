"""Contrôle explicite d’une réception HTTP locale, hors des tests unitaires."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import threading

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from ml.forecast_notification import send_local_warning  # noqa: E402


def main():
    received = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            raw = self.rfile.read(int(self.headers["Content-Length"]))
            received.append(json.loads(raw))
            self.send_response(204)
            self.end_headers()

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    try:
        with TemporaryDirectory(prefix="loganalyzer-notification-") as folder:
            endpoint = f"http://127.0.0.1:{server.server_port}/alerts"
            journal = Path(folder) / "journal.sqlite"
            alert = {
                "id": "local-notification-test",
                "status": "warning",
                "test": True,
                "message": "Notification de test uniquement.",
            }

            first = send_local_warning(alert, endpoint, journal)
            second = send_local_warning(alert, endpoint, journal)

            if first["status"] != "delivered" or received != [alert]:
                raise RuntimeError("Réception HTTP non confirmée.")
            if second["status"] != "already_recorded":
                raise RuntimeError("Protection contre les doublons incorrecte.")

            print("VALIDÉ : une notification HTTP réellement reçue en local.")
            print("VALIDÉ : deuxième envoi bloqué, un seul message reçu.")
            print("Aucune donnée du site ni aucun service externe modifié.")
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)


if __name__ == "__main__":
    main()
