"""Afficher les 24 heures suivant le corpus historique validé."""
from datetime import datetime, timezone
from html import escape
import hashlib
import json
from pathlib import Path
import re

from evaluate_error_forecast import canonical, predict


ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "docs/ml/preuves/forecast-v1"
OUTPUT = ROOT / "app/static/ml"


def date(key):
    return datetime.fromtimestamp(
        key / 1000, timezone.utc
    ).strftime("%d/%m/%Y à %H:%M UTC")


def main():
    series = json.loads((DATA / "series.json").read_text(encoding="utf-8"))
    policy = json.loads(
        (DATA / "frozen-policy.json").read_text(encoding="utf-8")
    )
    digest = hashlib.sha256(canonical(series)).hexdigest()
    if digest != policy["series_sha256"]:
        raise RuntimeError("Le corpus diffère de celui enregistré.")

    if len(series) != 168:
        raise RuntimeError("Corpus historique inattendu.")
    keys = [row["key"] for row in series]
    if any(b - a != 3600000 for a, b in zip(keys, keys[1:])):
        raise RuntimeError("Historique discontinu.")
    if policy["selected_on_validation"] != "ridge":
        raise RuntimeError("Cette version attend le candidat ridge retenu.")

    future = [keys[-1] + 3600000 * hour for hour in range(1, 25)]
    values = predict(
        policy["ridge_model"],
        [row["errors_5xx"] for row in series],
        future,
    )
    radius = policy["uncertainty"]["radius"]
    rows = [
        {
            "timestamp": key,
            "predicted": value,
            "lower": max(0, value - radius),
            "upper": value + radius,
        }
        for key, value in zip(future, values)
    ]
    if any(
        not 0 <= row[field] < float("inf")
        for row in rows for field in ("predicted", "lower", "upper")
    ):
        raise RuntimeError("Prévision invalide.")

    report = {
        "mode": "historical_outlook",
        "source_index": "loganalyzer-logs-ml-test-volume-v1",
        "source_sha256": digest,
        "last_observed_hour": date(keys[-1]),
        "forecast_start": date(future[0]),
        "forecast_end_exclusive": date(future[-1] + 3600000),
        "total_expected": sum(values),
        "model": "Modèle ridge enregistré ; aucun nouvel entraînement",
        "limitations": [
            "Données synthétiques anciennes ; aucune prévision pour demain.",
            "Fourchette indicative issue du test historique.",
            "La collecte récente n’est pas raccordée à cette prévision.",
        ],
        "predictions": rows,
    }

    total = f"{sum(values):.1f}".replace(".", ",")
    table = []
    for row in rows:
        table.append(
            "<tr><td>" + escape(date(row["timestamp"])) + "</td>"
            + "".join(
                "<td>" + f"{row[field]:.2f}".replace(".", ",") + "</td>"
                for field in ("predicted", "lower", "upper")
            )
            + "</tr>"
        )

    content = f"""
<header>
  <span class="badge">Prévision après les dernières données</span>
  <h1>Erreurs prévues sur les 24 heures suivantes</h1>
  <p>Du {escape(date(future[0]))}
     au {escape(date(future[-1] + 3600000))}.</p>
</header>
<section class="note">
  <strong>Données anciennes : ceci n’est pas une prévision pour demain.</strong>
  <p>Cette estimation suit notre dernière journée de données de novembre.</p>
</section>
<section>
  <h2>Environ {total} erreurs prévues au total sur ces 24 heures</h2>
  <p>Le tableau montre le nombre estimé pour chaque heure.
     Une valeur de 6,22 signifie environ 6 erreurs pendant cette heure.</p>
  <p>Les valeurs réelles ne sont pas encore comparées dans cette vue.</p>
</section>
<section>
  <h2>Prévisions heure par heure</h2>
  <p>La marge donne une indication ; le nombre réel peut sortir de cette marge.</p>
  <div class="table-wrap">
    <table>
      <thead><tr>
        <th>Début de l’heure</th><th>Erreurs prévues</th>
        <th>Estimation basse</th><th>Estimation haute</th>
      </tr></thead>
      <tbody>{''.join(table)}</tbody>
    </table>
  </div>
</section>
<p><a href="/static/ml/forecast-v1.html">Voir le test du modèle</a></p>
"""
    source = (OUTPUT / "forecast-v1.html").read_text(encoding="utf-8")
    page, count = re.subn(
        r"<main\b[^>]*>.*?</main>",
        '<main class="forecast-main" id="main-content">'
        + content + "</main>",
        source, count=1, flags=re.S,
    )
    if count != 1:
        raise RuntimeError("Structure de page inattendue.")
    page = re.sub(r"<script\b[^>]*>.*?</script>", "", page, flags=re.S)
    page = re.sub(
        r"<title>.*?</title>",
        "<title>Prévisions sur 24 heures — LogAnalyzer</title>",
        page,
    )
    (OUTPUT / "forecast-next.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False),
        encoding="utf-8",
    )
    (OUTPUT / "forecast-next.html").write_text(page, encoding="utf-8")

    # FORECAST_NAVIGATION_SYNC
    from fix_forecast_navigation import update_page, NEXT
    update_page(OUTPUT / "forecast-next.html", NEXT)

    # FORECAST_ALERT_DISPLAY
    from render_forecast_alert import render_alert
    render_alert()

    print("Période :", report["forecast_start"], "→", report["forecast_end_exclusive"])
    print("Total estimé :", total, "erreurs")
    print("Page : http://localhost:48000/static/ml/forecast-next.html")


if __name__ == "__main__":
    main()
