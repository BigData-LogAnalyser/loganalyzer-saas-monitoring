"""SCRUM-39 — prévision expérimentale des erreurs HTTP, laboratoire ML.

168 heures : apprentissage 96, validation 24, calibration 24, test final 24.
Référence : répéter la veille. Candidat : régression ridge autorégressive.
Les paramètres sont choisis uniquement sur validation, avant lecture du test.
"""
import csv
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "checks"))
from setup_ml import call  # noqa: E402 - import après préparation de sys.path
import numpy as np  # noqa: E402 - import après préparation de sys.path

INDEX = "loganalyzer-logs-ml-test-volume-v1"
OUT = ROOT / "docs/ml/preuves/forecast-v1"
ALPHAS = (0.1, 1.0, 10.0, 100.0)
HORIZON = 24


def save(name, value):
    path = OUT / name
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    tmp.replace(path)


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def features(history, target_key):
    if len(history) < 24:
        raise ValueError("Au moins 24 valeurs passées sont requises.")
    hour = (target_key // 3600000) % 24
    return np.array([history[-1], history[-2], history[-3], history[-24],
                     np.mean(history[-6:]), np.mean(history[-24:]),
                     math.sin(2 * math.pi * hour / 24),
                     math.cos(2 * math.pi * hour / 24)], dtype=float)


def fit(values, keys, alpha):
    x = np.array([features(values[:t], keys[t]) for t in range(24, len(values))])
    y = np.array(values[24:], dtype=float)
    mean = x.mean(axis=0)
    scale = x.std(axis=0)
    scale[scale == 0] = 1
    z = (x - mean) / scale
    intercept = float(y.mean())
    weights = np.linalg.solve(z.T @ z + alpha * np.eye(z.shape[1]), z.T @ (y - intercept))
    return {"alpha": alpha, "mean": mean.tolist(), "scale": scale.tolist(),
            "intercept": intercept, "weights": weights.tolist()}


def predict(model, past, future_keys):
    history = list(past)
    predictions = []
    for key in future_keys:
        vector = features(history, key)
        vector = (vector - np.array(model["mean"])) / np.array(model["scale"])
        value = max(0.0, float(model["intercept"] + vector @ np.array(model["weights"])))
        predictions.append(value)
        history.append(value)
    return predictions


def baseline(past, horizon=24):
    history = list(past)
    result = []
    for _ in range(horizon):
        value = float(history[-24])
        result.append(value)
        history.append(value)
    return result


def metrics(actual, predicted):
    actual = np.asarray(actual, dtype=float)
    error = np.asarray(predicted, dtype=float) - actual
    total = float(actual.sum())
    return {"mae": float(np.mean(np.abs(error))),
            "rmse": float(np.sqrt(np.mean(error ** 2))),
            "wape": float(np.abs(error).sum() / total) if total else None}


def main():
    if call("/").get("cluster_name") != "loganalyzer-ml":
        raise SystemExit("Le laboratoire ML est requis.")
    OUT.mkdir(parents=True, exist_ok=True)
    if any(OUT.iterdir()):
        raise SystemExit(
            "Dossier forecast-v1 déjà utilisé : résultats conservés, "
            "aucune réévaluation. Affichez metrics.json s’il existe.")
    response = call(f"/{INDEX}/_search", {
        "size": 0, "query": {"term": {"event.dataset": "saas.http"}},
        "aggs": {"hours": {
            "date_histogram": {"field": "@timestamp", "fixed_interval": "1h", "min_doc_count": 0},
            "aggs": {"errors": {"filter": {"range": {"http.response.status_code": {"gte": 500, "lt": 600}}}}},
        }},
    }, "POST")
    if response.get("timed_out") or response.get("_shards", {}).get("failed", 0):
        raise RuntimeError("Lecture Elasticsearch incomplète.")
    rows = response["aggregations"]["hours"]["buckets"]
    if len(rows) != 168:
        raise RuntimeError(f"Cette expérience nécessite les 168 heures prévues ; obtenu : {len(rows)}.")
    keys = [row["key"] for row in rows]
    if any(b - a != 3600000 for a, b in zip(keys, keys[1:])):
        raise RuntimeError("Série horaire discontinue.")
    values = [int(row["errors"]["doc_count"]) for row in rows]
    series = [{"timestamp": row["key_as_string"], "key": row["key"],
               "http_requests": row["doc_count"], "errors_5xx": value}
              for row, value in zip(rows, values)]
    digest = hashlib.sha256(canonical(series)).hexdigest()
    save("series.json", series)
    plan = {
        "environment": "laboratoire-ml", "index": INDEX,
        "target": "Nombre d’erreurs HTTP 5xx par heure", "horizon_hours": 24,
        "series_sha256": digest,
        "split": {"training": [0, 96], "validation": [96, 120],
                  "calibration": [120, 144], "final_test": [144, 168]},
        "baseline": "Valeur de la même heure la veille",
        "candidate": "Régression ridge sur retards, moyennes passées et heure UTC",
        "alpha_candidates": list(ALPHAS), "selection_metric": "MAE de validation",
        "forecast_mode": "24 heures récursives ; aucune valeur future injectée",
        "numpy_version": np.__version__,
        "limitations": [
            "Sept jours seulement ; aucune validation d’une saisonnalité hebdomadaire.",
            "Corpus synthétique : les résultats ne prouvent pas une utilité en production.",
            "Zéro compté ne distingue pas absence d’erreur et absence de collecte.",
            "Bande d’incertitude indicative, calibrée sur une seule journée.",
        ],
    }
    save("experiment-plan.json", plan)
    started = time.monotonic()
    # Réglage sur validation, sans utiliser les périodes de calibration ou de test.
    development = []
    for alpha in ALPHAS:
        model = fit(values[:96], keys[:96], alpha)
        prediction = predict(model, values[:96], keys[96:120])
        development.append({"alpha": alpha, **metrics(values[96:120], prediction)})
    best = min(development, key=lambda row: (row["mae"], row["alpha"]))
    baseline_validation = metrics(values[96:120], baseline(values[:96]))
    selected = "ridge" if best["mae"] < baseline_validation["mae"] else "baseline"
    # Calibration de la bande sur une période distincte du réglage.
    calibration_model = fit(values[:120], keys[:120], best["alpha"])
    calibration_prediction = (predict(calibration_model, values[:120], keys[120:144])
                              if selected == "ridge" else baseline(values[:120]))
    residuals = sorted(abs(a - b) for a, b in zip(values[120:144], calibration_prediction))
    rank = min(len(residuals), math.ceil(0.90 * (len(residuals) + 1)))
    radius = float(residuals[rank - 1])
    final_model = fit(values[:144], keys[:144], best["alpha"])
    frozen = {
        "series_sha256": digest, "selected_on_validation": selected,
        "ridge_alpha": best["alpha"], "ridge_validation": development,
        "baseline_validation": baseline_validation,
        "uncertainty": {"method": "Bande symétrique, résidus absolus de calibration",
                        "nominal_level": 0.90, "radius": radius, "calibration_hours": 24,
                        "coverage_guaranteed": False},
        "ridge_model": final_model,
    }
    # Écrire le choix et les paramètres AVANT l'évaluation finale.
    save("frozen-policy.json", frozen)
    actual = values[144:168]
    reference = baseline(values[:144])
    candidate = predict(final_model, values[:144], keys[144:168])
    chosen = candidate if selected == "ridge" else reference
    predictions = []
    for row, a, b, c, chosen_value in zip(series[144:168], actual, reference, candidate, chosen):
        predictions.append({"timestamp": row["timestamp"], "actual": a,
                            "baseline": b, "ridge": c, "selected": chosen_value,
                            "lower": max(0.0, chosen_value - radius), "upper": chosen_value + radius})
    save("final-predictions.json", predictions)
    with (OUT / "final-predictions.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(predictions[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(predictions)
    reference_metrics = metrics(actual, reference)
    candidate_metrics = metrics(actual, candidate)
    report = {
        "environment": "laboratoire-ml", "series_sha256": digest,
        "hours": 168, "total_errors": sum(values), "selected_on_validation": selected,
        "ridge_alpha": best["alpha"], "final_test_hours": 24,
        "baseline": reference_metrics, "ridge": candidate_metrics,
        "selected": metrics(actual, chosen),
        "ridge_mae_improvement_percent": (
            100 * (reference_metrics["mae"] - candidate_metrics["mae"]) / reference_metrics["mae"]
            if reference_metrics["mae"] else None),
        "selected_interval_observed_coverage": sum(
            row["lower"] <= row["actual"] <= row["upper"] for row in predictions) / len(predictions),
        "interval_mean_width": float(np.mean([row["upper"] - row["lower"] for row in predictions])),
        "duration_seconds": round(time.monotonic() - started, 3),
        "limitations": plan["limitations"],
        "evaluated_at": datetime.now(timezone.utc).isoformat(),
    }
    save("metrics.json", report)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print("Preuves :", OUT)


if __name__ == "__main__":
    main()
