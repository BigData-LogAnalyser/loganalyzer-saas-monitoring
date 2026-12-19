"""Évaluer le modèle existant sur le corpus de démonstration vérifié."""
import hashlib
import json
import math
from pathlib import Path

from evaluate_error_forecast import baseline, canonical, metrics, predict


ROOT = Path(__file__).resolve().parents[1]


def main():
    folder = ROOT / "docs/ml/preuves"
    forecast = json.loads(
        (folder / "forecast-demo-next.json").read_text(encoding="utf-8")
    )
    manifest = json.loads((
        Path.home() / ".local/state/loganalyzer/ml/imports/test-files"
        / "forecast-demo-20261219T01-manifest.json"
    ).read_text(encoding="utf-8"))
    series = manifest["expected_hours"]

    if (
        not forecast.get("source_verified")
        or hashlib.sha256(canonical(series)).hexdigest()
        != forecast["source_sha256"]
    ):
        raise RuntimeError("La série ne correspond pas aux données vérifiées.")

    policy = json.loads(
        (folder / "forecast-v1/frozen-policy.json").read_text(encoding="utf-8")
    )
    model = policy["ridge_model"]
    values = [row["errors_5xx"] for row in series]
    keys = [row["timestamp"] for row in series]

    # Préparer une marge sur une journée distincte de la comparaison.
    calibration = predict(model, values[:120], keys[120:144])
    residuals = sorted(
        abs(actual - estimated)
        for actual, estimated in zip(values[120:144], calibration)
    )
    rank = min(len(residuals), math.ceil(0.90 * (len(residuals) + 1)))
    radius = residuals[rank - 1]

    # Les valeurs de la dernière journée ne sont pas injectées dans la prévision.
    candidate = predict(model, values[:144], keys[144:168])
    reference = baseline(values[:144])
    actual = values[144:168]
    candidate_metrics = metrics(actual, candidate)
    reference_metrics = metrics(actual, reference)

    report = {
        "purpose": "Évaluation de transfert sur un corpus synthétique connu",
        "service": manifest["service"],
        "source_sha256": forecast["source_sha256"],
        "model_changed": False,
        "comparison_hours": 24,
        "baseline": reference_metrics,
        "candidate": candidate_metrics,
        "candidate_better_on_this_day": (
            candidate_metrics["mae"] < reference_metrics["mae"]
        ),
        "indicative_radius": radius,
        "observed_interval_coverage": sum(
            max(0, predicted - radius) <= observed <= predicted + radius
            for observed, predicted in zip(actual, candidate)
        ) / 24,
        "production_validated": False,
        "limitations": [
            "Une seule journée comparée, sur des données synthétiques.",
            "Corpus déjà consulté pendant le développement.",
            "Cette comparaison ne constitue pas un nouveau test final indépendant.",
            "La marge et la qualité ne sont pas garanties sur les jours suivants.",
        ],
    }
    output = folder / "forecast-demo-evaluation.json"
    output.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    print("Écart moyen — même heure la veille :",
          round(reference_metrics["mae"], 2), "erreurs par heure")
    print("Écart moyen — modèle existant :",
          round(candidate_metrics["mae"], 2), "erreurs par heure")
    print("Modèle meilleur sur cette journée :",
          report["candidate_better_on_this_day"])
    print("Rapport enregistré :", output)


if __name__ == "__main__":
    main()
