"""Unifier la navigation des deux vues de prévision."""
from pathlib import Path
import re


ROOT = Path(__file__).resolve().parents[1]
NEXT = "/static/ml/forecast-next.html"
TEST = "/static/ml/forecast-v1.html"


def update_sidebar(match):
    return match.group().replace(
        'href="' + TEST + '"',
        'href="' + NEXT + '"',
    )


def update_page(path, current):
    text = path.read_text(encoding="utf-8")
    text = re.sub(
        r"<nav\b[^>]*>.*?</nav>", update_sidebar, text, flags=re.S
    )

    # Retirer une ancienne version des onglets, si présente.
    text = re.sub(
        r'<nav id="forecast-tabs".*?</nav>', "", text, flags=re.S
    )
    text = re.sub(
        r'<style id="forecast-tabs-style">.*?</style>',
        "", text, flags=re.S,
    )

    tabs = '<nav id="forecast-tabs" aria-label="Vues de prévision">'
    for url, label in (
        (NEXT, "Prévisions sur 24 heures"),
        (TEST, "Résultats du test"),
    ):
        active = ' aria-current="page"' if url == current else ""
        tabs += f'<a href="{url}"{active}>{label}</a>'
    tabs += "</nav>"

    style = """
<style id="forecast-tabs-style">
#forecast-tabs{
  display:flex;flex-wrap:wrap;gap:10px;margin:0 0 24px;
  padding:0;background:transparent
}
#forecast-tabs a{
  display:inline-block;padding:10px 16px;border:1px solid #c5d3e3;
  border-radius:8px;background:white;color:#24435f;text-decoration:none
}
#forecast-tabs a[aria-current="page"]{
  background:#1464e9;color:white;border-color:#1464e9;font-weight:650
}
#forecast-tabs a:focus-visible{outline:3px solid #79b8ff;outline-offset:3px}
</style>
"""
    text, count = re.subn(
        r"(<main\b[^>]*>)",
        lambda match: match.group() + tabs,
        text, count=1,
    )
    if count != 1:
        raise RuntimeError(f"Contenu principal introuvable : {path}")
    text = text.replace("</head>", style + "</head>", 1)

    if current == NEXT:
        text = text.replace(
            '<p><a href="' + TEST + '">Voir le test du modèle</a></p>',
            "",
        )
    path.write_text(text, encoding="utf-8")
    print("Navigation corrigée :", path.relative_to(ROOT))


def main():
    # Toutes les rubriques du site ouvrent désormais la prévision.
    for path in (ROOT / "app/templates").rglob("*.html"):
        original = path.read_text(encoding="utf-8")
        updated = re.sub(
            r"<nav\b[^>]*>.*?</nav>",
            update_sidebar, original, flags=re.S,
        )
        if updated != original:
            path.write_text(updated, encoding="utf-8")

    # Mettre également à jour la navigation du dashboard des anomalies.
    anomaly = ROOT / "app/static/ml/anomalies.html"
    if anomaly.exists():
        text = anomaly.read_text(encoding="utf-8")
        text = re.sub(
            r"<nav\b[^>]*>.*?</nav>", update_sidebar, text, flags=re.S
        )
        anomaly.write_text(text, encoding="utf-8")

    update_page(ROOT / "checks/templates/forecast-v1.html", TEST)
    for filename, current in (
        ("forecast-v1.html", TEST),
        ("forecast-next.html", NEXT),
    ):
        path = ROOT / "app/static/ml" / filename
        if path.exists():
            update_page(path, current)

    # La page suivante est générée depuis la page de test :
    # réappliquer les onglets appropriés à chaque génération.
    generator = ROOT / "checks/render_next_forecast.py"
    text = generator.read_text(encoding="utf-8")
    marker = "    # FORECAST_NAVIGATION_SYNC"
    if marker not in text:
        anchor = '    print("Période :",'
        if anchor not in text:
            raise RuntimeError("Point de raccordement du générateur introuvable.")
        hook = (
            marker + "\n"
            "    from fix_forecast_navigation import update_page, NEXT\n"
            '    update_page(OUTPUT / "forecast-next.html", NEXT)\n\n'
        )
        text = text.replace(anchor, hook + anchor, 1)
        generator.write_text(text, encoding="utf-8")


if __name__ == "__main__":
    main()
