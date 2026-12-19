"""Évaluer une prévision avant tout envoi de notification."""
import math


def evaluate_forecast(rows, now_ms, threshold=10, max_age_hours=2):
    if not math.isfinite(threshold) or threshold <= 0:
        raise ValueError("Le seuil doit être un nombre positif.")
    if len(rows) != 24:
        raise ValueError("La prévision doit contenir exactement 24 heures.")

    for row in rows:
        if not all(
            isinstance(row.get(field), (int, float))
            and not isinstance(row[field], bool)
            and math.isfinite(row[field])
            for field in ("timestamp", "predicted")
        ):
            raise ValueError("Prévision incorrecte.")
        if row["predicted"] < 0:
            raise ValueError("Le nombre prévu ne peut pas être négatif.")

    times = [row["timestamp"] for row in rows]
    if any(b - a != 3600000 for a, b in zip(times, times[1:])):
        raise ValueError("Les heures doivent se suivre sans interruption.")

    age = now_ms - times[0]
    if age < 0:
        return {"status": "blocked", "reason": "Prévision datée dans le futur."}
    if age > max_age_hours * 3600000:
        return {"status": "blocked", "reason": "Prévision trop ancienne."}

    concerned = [
        row for row in rows
        if row["timestamp"] + 3600000 > now_ms
        and row["predicted"] >= threshold
    ]
    return {
        "status": "warning" if concerned else "normal",
        "threshold_per_hour": threshold,
        "hours": concerned,
        "notification_sent": False,
    }
