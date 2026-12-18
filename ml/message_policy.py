"""Compléter la classification ML par des règles d'authentification."""

from ml.auth_outcome import detect_auth_outcome


AUTH_CATEGORIES = {"auth_success", "auth_failure"}


def decide_message(message, predicted_category, potentially_novel=False):
    """Conserver la prédiction ou appliquer une décision explicable."""
    result = {
        "model_category": predicted_category,
        "category": predicted_category,
        "decision_source": "classifier",
        "auth_evidence": [],
    }

    if potentially_novel:
        return {
            **result,
            "category": "unknown",
            "decision_source": "novelty_filter",
        }

    if predicted_category not in AUTH_CATEGORIES:
        return result

    auth = detect_auth_outcome(message)
    result["auth_evidence"] = auth["evidence"]

    if auth["outcome"] in {"success", "failure"}:
        return {
            **result,
            "category": f"auth_{auth['outcome']}",
            "decision_source": "explicit_auth_rule",
        }

    return {
        **result,
        "category": "undetermined",
        "decision_source": "auth_abstention",
    }
