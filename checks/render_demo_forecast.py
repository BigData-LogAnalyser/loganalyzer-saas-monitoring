"""Afficher la prévision du corpus de démonstration vérifié."""
from datetime import datetime, timezone
from html import escape
import json
from pathlib import Path
import re

from render_forecast_alert import render_alert


ROOT = Path(__file__).resolve().parents[1]
FOLDER = ROOT / "app/static/ml"


def date(timestamp):
    return datetime.fromtimestamp(
        timestamp / 1000, timezone.utc
    ).strftime("%d/%m/%Y à %H:%M UTC")


def main():
    data = json.loads(
        (ROOT / "docs/ml/preuves/forecast-demo-next.json")
        .read_text(encoding="utf-8")
    )
    if not data.get("source_verified") or not data.get("synthetic"):
        raise RuntimeError("Corpus de démonstration vérifié requis.")

    rows = data["predictions"]
    if len(rows) != 24:
        raise RuntimeError("24 prévisions sont requises.")
    if any(not 0 <= row["predicted"] < float("inf") for row in rows):
        raise RuntimeError("Valeur de prévision incorrecte.")
    if any(
        b["timestamp"] - a["timestamp"] != 3600000
        for a, b in zip(rows, rows[1:])
    ):
        raise RuntimeError("Les heures ne se suivent pas.")

    # DEMO_UNCERTAINTY_BAND
    interval_evaluation = json.loads(
        (ROOT / "docs/ml/preuves/forecast-demo-evaluation.json")
        .read_text(encoding="utf-8")
    )
    if interval_evaluation["source_sha256"] != data["source_sha256"]:
        raise RuntimeError("La marge concerne une autre série.")
    radius = interval_evaluation["indicative_radius"]
    if not isinstance(radius, (int, float)) or not 0 <= radius < float("inf"):
        raise RuntimeError("Marge incorrecte.")

    for row in rows:
        row["lower"] = max(0, row["predicted"] - radius)
        row["upper"] = row["predicted"] + radius

    maximum = max(1, max(row["upper"] for row in rows) * 1.2)
    upper_points = [
        f'{60 + i * 880 / 23:.2f},{250 - row["upper"] / maximum * 200:.2f}'
        for i, row in enumerate(rows)
    ]
    lower_points = [
        f'{60 + i * 880 / 23:.2f},{250 - row["lower"] / maximum * 200:.2f}'
        for i, row in enumerate(rows)
    ]
    band = (
        '<polygon points="'
        + " ".join(upper_points + list(reversed(lower_points)))
        + '" fill="#d9e8fb" stroke="none"/>'
    )

    points = " ".join(
        f'{60 + i * 880 / 23:.2f},{250 - row["predicted"] / maximum * 200:.2f}'
        for i, row in enumerate(rows)
    )
    grid = ""
    for step in range(5):
        value = maximum * step / 4
        y = 250 - value / maximum * 200
        grid += (
            f'<line x1="60" x2="940" y1="{y}" y2="{y}" stroke="#dce4ee"/>'
            f'<text x="10" y="{y + 4}">{value:.1f}</text>'
        )
    labels = ""
    for i in range(0, 24, 3):
        hour = datetime.fromtimestamp(
            rows[i]["timestamp"] / 1000, timezone.utc
        ).strftime("%H:%M")
        labels += f'<text x="{60 + i * 880 / 23}" y="280">{hour}</text>'

    table = "".join(
        "<tr><td>" + escape(date(row["timestamp"])) + "</td><td>"
        + f'{row["predicted"]:.2f}'.replace(".", ",") + "</td></tr>"
        for row in rows
    )
    start = date(rows[0]["timestamp"])
    end = date(rows[-1]["timestamp"] + 3600000)
    total = f'{data["total_expected"]:.1f}'.replace(".", ",")

    page_path = FOLDER / "forecast-next.html"
    page = page_path.read_text(encoding="utf-8")
    tabs = re.search(r'<nav id="forecast-tabs".*?</nav>', page, re.S)
    if not tabs:
        raise RuntimeError("Onglets de prévision introuvables.")

    content = f"""
<header>
  <span class="badge">Démonstration sur données synthétiques</span>
  <h1>Erreurs prévues sur 24 heures</h1>
  <p>Du {escape(start)} au {escape(end)}.</p>
  <p>Service : <strong>{escape(data["service"])}</strong></p>
</header>
<section>
  <h2>Environ {total} erreurs prévues sur cette période</h2>
  <p>Ces estimations utilisent les 168 heures importées et vérifiées.</p>
  <p>Le modèle a été évalué sur une journée de ce service.
     Cette démonstration ne valide pas son utilisation en production.</p>
</section>
<section>
  <h2>Nombre d’erreurs prévu pour chaque heure</h2>
  <p>La courbe montre une estimation, pas des erreurs déjà observées.</p>
  <div class="chart-wrap">
    <svg viewBox="0 0 1000 310" role="img"
         aria-label="Prévisions horaires ; valeurs disponibles dans le tableau">
      {grid}
      {band}
      <polyline points="{points}" fill="none" stroke="#176bdf" stroke-width="3"/>
      {labels}
      <text x="60" y="25">Erreurs prévues par heure</text>
      <text x="940" y="305" text-anchor="end">Heure UTC</text>
    </svg>
  </div>
  <p>La zone bleu clair montre une marge autour de l’estimation.
     Elle est calculée sur une journée de démonstration ;
     le nombre réel d’erreurs peut sortir de cette zone.</p>
</section>
<section>
  <h2>Prévisions heure par heure</h2>
  <div class="table-wrap"><table>
    <thead><tr><th>Début de l’heure</th><th>Erreurs prévues</th></tr></thead>
    <tbody>{table}</tbody>
  </table></div>
</section>
"""

    # DISPLAY_DEMO_EVALUATION
    evaluation = json.loads(
        (ROOT / "docs/ml/preuves/forecast-demo-evaluation.json")
        .read_text(encoding="utf-8")
    )
    if evaluation["source_sha256"] != data["source_sha256"]:
        raise RuntimeError("L’évaluation concerne une autre série.")

    simple = evaluation["baseline"]["mae"]
    candidate = evaluation["candidate"]["mae"]
    simple_text = f"{simple:.2f}".replace(".", ",")
    candidate_text = f"{candidate:.2f}".replace(".", ",")
    conclusion = (
        "Le modèle fait légèrement mieux sur cette journée."
        if candidate < simple else
        "Le modèle ne fait pas mieux que la méthode simple sur cette journée."
    )
    evaluation_panel = (
        '<section id="forecast-evaluation">'
        "<h2>Vérification sur une journée passée</h2>"
        "<p>Nous avons caché les résultats de cette journée au modèle "
        "pendant son calcul, puis comparé ses prévisions aux vraies valeurs.</p>"
        "<p>Écart moyen de la méthode « même heure la veille » : "
        "<strong>" + simple_text + " erreur par heure</strong>.</p>"
        "<p>Écart moyen du modèle : <strong>"
        + candidate_text + " erreur par heure</strong>.</p>"
        "<p>" + conclusion + "</p>"
        "<p>Ce résultat concerne une journée de démonstration. "
        "Il ne garantit pas la qualité des prochaines prévisions.</p>"
        "</section>"
    )
    content += evaluation_panel

    replacement = (
        '<main class="forecast-main" id="main-content">'
        + tabs.group() + content + "</main>"
    )
    page, count = re.subn(
        r"<main\b[^>]*>.*?</main>",
        lambda match: replacement,
        page, count=1, flags=re.S,
    )
    if count != 1:
        raise RuntimeError("Contenu principal introuvable.")

    (FOLDER / "forecast-next.json").write_text(
        json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False),
        encoding="utf-8",
    )
    page_path.write_text(page, encoding="utf-8")
    render_alert()
    print("Prévision de démonstration affichée :", start, "→", end)


if __name__ == "__main__":
    main()
