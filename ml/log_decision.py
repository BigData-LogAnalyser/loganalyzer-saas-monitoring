"""Décision explicable sur un document ECS.

Les propositions ML ne deviennent pas automatiquement des tags confirmés.
Les règles textuelles restent limitées aux formulations couvertes.
"""

from ml.auth_outcome import detect_auth_outcome


def object_field(document, name):
    value = document.get(name, {})
    return value if isinstance(value, dict) else {}


def analyze_log(document, model_category=None, rejection_reason=None):
    """Séparer sujet, résultat, proposition ML et niveau de décision."""
    if not isinstance(document, dict):
        raise TypeError("Un document ECS est attendu.")

    message = document.get("message", "")
    if not isinstance(message, str):
        raise TypeError("Le message doit être une chaîne.")

    event = object_field(document, "event")
    http = object_field(document, "http")
    response = object_field(http, "response")
    category = event.get("category", [])
    if isinstance(category, str):
        category = [category]
    if not isinstance(category, list):
        category = []

    dataset = event.get("dataset")
    if "authentication" in category:
        topic = "authentication"
    elif dataset == "saas.http":
        topic = "http"
    elif dataset == "saas.database":
        topic = "database"
    else:
        topic = "unknown"

    result = {
        "topic": topic,
        "outcome": "unknown",
        "decision": "undetermined",
        "confirmed_category": None,
        "suggested_category": model_category,
        "evidence": [],
        "reasons": [],
        "http_status_code": None,
        "http_status_class": None,
    }

    # Un statut HTTP renseigne sur la réponse HTTP, pas sur toute
    # l'opération métier décrite par le message.
    status = response.get("status_code")
    if type(status) is int and 100 <= status <= 599:
        result["http_status_code"] = status
        result["http_status_class"] = f"{status // 100}xx"

    structured_outcome = event.get("outcome")
    if structured_outcome in {"success", "failure"}:
        result["outcome"] = structured_outcome
        result["evidence"].append({
            "source": "event.outcome",
            "value": structured_outcome,
        })
    elif structured_outcome not in (None, "unknown"):
        result["reasons"].append("invalid_structured_outcome")

    auth = detect_auth_outcome(message)

    # Une décision textuelle explicite peut identifier l'authentification.
    # Une simple prédiction auth_success du ML ne suffit pas.
    if auth["outcome"] in {"success", "failure"}:
        if topic not in {"unknown", "authentication"}:
            result["reasons"].append("topic_conflict")
        else:
            result["topic"] = "authentication"
            result["evidence"].append({
                "source": "auth_text_rule",
                "value": auth["outcome"],
                "matches": auth["evidence"],
            })
            if (
                structured_outcome in {"success", "failure"}
                and structured_outcome != auth["outcome"]
            ):
                result["outcome"] = "unknown"
                result["reasons"].append("outcome_conflict")
            else:
                result["outcome"] = auth["outcome"]

    elif auth["reason"] in {
        "conflicting_outcomes",
        "ambiguous_or_unsupported_expression",
        "unsupported_negation",
    }:
        result["reasons"].append("ambiguous_auth_text")

    if result["reasons"]:
        result["decision"] = "review_required"
        return result

    if (
        result["topic"] == "authentication"
        and result["outcome"] in {"success", "failure"}
    ):
        result["confirmed_category"] = f"auth_{result['outcome']}"
        result["decision"] = "confirmed_by_explicit_evidence"
        return result

    if rejection_reason:
        result["decision"] = "unknown_candidate"
        result["reasons"].append(rejection_reason)
    elif model_category:
        result["decision"] = "suggestion_only"
        result["reasons"].append("insufficient_explicit_evidence")
    else:
        result["reasons"].append("insufficient_evidence")

    return result
