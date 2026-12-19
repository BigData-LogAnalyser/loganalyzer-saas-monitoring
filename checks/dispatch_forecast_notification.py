"""Vérifier une prévision puis, sur demande, notifier un récepteur local."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from ml.forecast_alert import evaluate_forecast  # noqa: E402
from ml.forecast_notification import send_local_warning  # noqa: E402


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--endpoint")
    parser.add_argument("--threshold", type=float, default=10)
    args = parser.parse_args()

    if args.apply and not args.endpoint:
        parser.error("--apply nécessite --endpoint.")

    data = json.loads(
        (ROOT / "app/static/ml/forecast-next.json").read_text(encoding="utf-8")
    )
    result = evaluate_forecast(
        data["predictions"],
        datetime.now(timezone.utc).timestamp() * 1000,
        threshold=args.threshold,
    )

    if data.get("model_validated_for_this_source") is not True:
        print("Aucun envoi : modèle non validé pour une utilisation réelle.")
        return

    if result["status"] != "warning":
        print("Aucun envoi :", result.get("reason", "aucun dépassement prévu."))
        return

    identity = json.dumps({
        "service": data.get("service"),
        "predictions": data["predictions"],
        "threshold": args.threshold,
    }, sort_keys=True, allow_nan=False).encode()

    alert = {
        **result,
        "id": hashlib.sha256(identity).hexdigest(),
        "service": data.get("service"),
        "message": "Un dépassement du seuil d’erreurs est prévu.",
    }

    if not args.apply:
        print("Alerte à envoyer — aperçu uniquement :")
        print(json.dumps(alert, ensure_ascii=False, indent=2))
        return

    journal = (
        Path.home() / ".local/state/loganalyzer/ml"
        / "notifications/forecast.sqlite"
    )
    delivery = send_local_warning(alert, args.endpoint, journal)
    print("Résultat de l’envoi :", delivery["status"])
    if delivery["status"] in {"failed", "uncertain"}:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
