"""Afficher l’état de l’alerte préventive sans envoyer de notification."""
from datetime import datetime, timezone
from html import escape
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from ml.forecast_alert import evaluate_forecast  # noqa: E402


def render_alert():
    folder = ROOT / "app/static/ml"
    data = json.loads(
        (folder / "forecast-next.json").read_text(encoding="utf-8")
    )
    result = evaluate_forecast(
        data["predictions"],
        datetime.now(timezone.utc).timestamp() * 1000,
        threshold=10,
    )
    # BLOCK_UNVALIDATED_FORECAST
    if data.get("model_validated_for_this_source") is False:
        result = {"status": "blocked", "reason":
                  "Évaluation limitée à une démonstration ; utilisation réelle non validée."}

    messages = {
        "blocked": (
            "Alerte préventive inactive",
            result.get("reason", "Prévision inutilisable.")
            + " Aucune notification envoyée.",
        ),
        "normal": (
            "Pas de dépassement prévu",
            "Aucune heure restante n’atteint 10 erreurs prévues.",
        ),
        "warning": (
            "Hausse des erreurs à surveiller",
            "Au moins une heure restante atteint 10 erreurs prévues. "
            "Aucune notification envoyée : envoi non raccordé.",
        ),
    }
    title, message = messages[result["status"]]
    panel = (
        '<section id="forecast-alert" role="status">'
        "<h2>" + escape(title) + "</h2>"
        "<p>" + escape(message) + "</p>"
        "<p>Seuil de démonstration : 10 erreurs prévues sur une heure.</p>"
        "</section>"
    )
    path = folder / "forecast-next.html"
    page = path.read_text(encoding="utf-8")
    page = re.sub(
        r'<section id="forecast-alert".*?</section>',
        "", page, flags=re.S,
    )
    if "</header>" not in page:
        raise RuntimeError("En-tête de page introuvable.")
    page = page.replace("</header>", "</header>" + panel, 1)
    path.write_text(page, encoding="utf-8")

    # FORECAST_BADGE_STATE
    import hashlib

    predictions = data["predictions"]
    identity = json.dumps({
        "predictions": predictions,
        "threshold": 10,
    }, sort_keys=True, allow_nan=False).encode()
    state = {
        **result,
        "id": hashlib.sha256(identity).hexdigest(),
        "forecast_start_ms": predictions[0]["timestamp"],
        "valid_until_ms": predictions[0]["timestamp"] + 2 * 3600000,
    }
    (folder / "forecast-alert-state.json").write_text(
        json.dumps(state, ensure_ascii=False, indent=2, allow_nan=False),
        encoding="utf-8",
    )
    script = '<script src="/static/ml/forecast-badge.js" defer></script>'
    page = path.read_text(encoding="utf-8")
    if script not in page:
        path.write_text(
            page.replace("</body>", script + "</body>", 1),
            encoding="utf-8",
        )

    print(title, ":", message)


if __name__ == "__main__":
    render_alert()
