"""Afficher l'évaluation historique SCRUM-39 dans une page statique du laboratoire.
N'effectue aucun apprentissage, aucun calcul de nouvelle prévision et aucun appel réseau.
"""
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "docs/ml/preuves/forecast-v1"
OUTPUT = ROOT / "app/static/ml/forecast-v1.html"

PAGE = (Path(__file__).parent / "templates" / "forecast-v1.html").read_text(encoding="utf-8")


def main():
    metrics = json.loads((DATA / "metrics.json").read_text(encoding="utf-8"))
    policy = json.loads((DATA / "frozen-policy.json").read_text(encoding="utf-8"))
    series = json.loads((DATA / "series.json").read_text(encoding="utf-8"))
    predictions = json.loads((DATA / "final-predictions.json").read_text(encoding="utf-8"))
    canonical = json.dumps(series, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    digest = hashlib.sha256(canonical).hexdigest()
    if metrics.get("environment") != "laboratoire-ml":
        raise RuntimeError("Résultats extérieurs au laboratoire ML.")
    if digest != metrics["series_sha256"] or digest != policy["series_sha256"]:
        raise RuntimeError("Les résultats et la série ne correspondent pas.")
    if len(predictions) != 24 or len(series) != 168:
        raise RuntimeError("Période de test inattendue.")
    for actual, forecast in zip(series[-24:], predictions):
        if actual["timestamp"] != forecast["timestamp"] or actual["errors_5xx"] != forecast["actual"]:
            raise RuntimeError("Valeurs du test mal alignées.")
        for field in ("actual", "baseline", "ridge", "selected", "lower", "upper"):
            value = forecast[field]
            if not isinstance(value, (int, float)) or not 0 <= value < float("inf"):
                raise RuntimeError("Valeur graphique incorrecte.")
        if forecast["lower"] > forecast["upper"]:
            raise RuntimeError("Bornes de la fourchette incorrectes.")
    data = json.dumps({"metrics": metrics, "policy": policy, "predictions": predictions},
                      ensure_ascii=False, allow_nan=False)
    data = data.replace("<", "\\u003c").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    html = PAGE.replace("__DATA__", data)
    start = html.index("<script>")
    end = html.index("</script>", start)
    javascript = html[start + len("<script>"):end]
    OUTPUT.with_suffix(".js").write_text(
        "(function () {\n" + javascript + "\n})();\n",
        encoding="utf-8",
    )
    html = (
        html[:start]
        + '<script src="/static/ml/forecast-v1.js" defer></script>'
        + html[end + len("</script>"):]
    )
    OUTPUT.write_text(html, encoding="utf-8")
    print("Page créée :", OUTPUT)
    print("Aucun apprentissage ni test relancé.")
    print("Après mise à jour du serveur : http://localhost:48000/static/ml/forecast-v1.html")


if __name__ == "__main__":
    main()
