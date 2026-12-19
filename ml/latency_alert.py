"""Appliquer la politique de notification des lenteurs."""
import hashlib
import json
import math


def evaluate_latency(record, policy):
    jobs = {
        "loganalyzer-http-latency-5m-v1": "http-latency",
        "loganalyzer-sql-latency-5m-v1": "sql-latency",
    }
    analysis = jobs.get(record.get("job_id"))
    if (
        analysis is None
        or record.get("is_interim") is not False
        or record.get("function") != "high_mean"
        or record.get("field_name") != "event.duration"
    ):
        return {"status": "blocked", "reason": "Résultat non pris en charge."}

    actual = record.get("actual")
    upper = (record.get("anomaly_score_explanation") or {}).get("upper_confidence_bound")
    score = record.get("record_score")
    if (
        not isinstance(actual, list) or len(actual) != 1
        or not all(
            type(value) in (int, float) and math.isfinite(value)
            for value in (actual[0], upper, score)
        )
    ):
        return {"status": "blocked", "reason": "Mesures ou limite habituelle absentes."}

    threshold = policy["mean_duration_must_exceed_ms"][analysis]
    qualifies = (
        score >= policy["score_threshold"]
        and actual[0] / 1_000_000 > threshold
        and (not policy["require_above_model_upper_bound"] or actual[0] > upper)
    )
    identity = {
        key: record.get(key)
        for key in (
            "job_id", "timestamp", "detector_index",
            "partition_field_name", "partition_field_value",
        )
    }
    return {
        "status": "warning" if qualifies else "normal",
        "id": hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest(),
        "service": record.get("partition_field_value"),
        "timestamp": record["timestamp"],
        "score": score,
        "observed_ms": actual[0] / 1_000_000,
        "threshold_ms": threshold,
        "message": "Temps de réponse moyen inhabituellement élevé.",
    }


def evaluate_current_latency(record, policy, now_ms, max_age_seconds=600):
    """Autoriser uniquement les résultats récents de périodes terminées."""
    timestamp = record.get("timestamp")
    span = record.get("bucket_span")
    if (
        type(timestamp) not in (int, float)
        or not math.isfinite(timestamp)
        or type(span) is not int or span <= 0
        or type(now_ms) not in (int, float) or not math.isfinite(now_ms)
        or type(max_age_seconds) not in (int, float)
        or not math.isfinite(max_age_seconds) or max_age_seconds <= 0
    ):
        raise ValueError("Dates, durée ou délai de fraîcheur incorrects.")

    end = timestamp + span * 1000
    if end > now_ms:
        return {"status": "blocked", "reason": "Période non terminée."}
    if now_ms - end > max_age_seconds * 1000:
        return {"status": "blocked", "reason": "Anomalie trop ancienne."}
    return evaluate_latency(record, policy)
