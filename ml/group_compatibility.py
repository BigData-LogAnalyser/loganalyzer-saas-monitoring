"""Contrôler une proposition de rapprochement sans fusionner les groupes."""
import math

from ml.log_decision import analyze_log
from ml.recurrence import group_document


def assess_pair(first, second, similarity, minimum_similarity=0.70):
    if (
        type(similarity) not in (int, float)
        or not math.isfinite(similarity) or not 0 <= similarity <= 1
        or type(minimum_similarity) not in (int, float)
        or not math.isfinite(minimum_similarity)
        or not 0 <= minimum_similarity <= 1
    ):
        raise ValueError("Proximité ou seuil incorrect.")

    left = analyze_log(first)
    right = analyze_log(second)

    def result(status, reason):
        return {"status": status, "reason": reason, "automatic_merge": False}

    if any(item["decision"] == "review_required" for item in (left, right)):
        return result("review_required", "Informations ambiguës ou contradictoires.")

    def context(document):
        event = document.get("event", {})
        return (
            document.get("service", {}).get("name"),
            event.get("dataset"),
            event.get("action"),
            event.get("outcome"),
            document.get("http", {}).get("response", {}).get("status_code"),
        )

    if context(first) != context(second):
        return result("separate", "Services ou contextes différents.")

    if (
        left["outcome"] in {"success", "failure"}
        and right["outcome"] in {"success", "failure"}
        and left["outcome"] != right["outcome"]
    ):
        return result("separate", "Résultats opposés.")

    if group_document(first)["id"] == group_document(second)["id"]:
        return result("same_template", "Même formulation et même contexte.")

    if similarity < minimum_similarity:
        return result("separate", "Ressemblance insuffisante.")

    if (
        isinstance(first.get("event", {}).get("action"), str)
        and bool(first["event"]["action"].strip())
        and left["confirmed_category"] is not None
        and left["confirmed_category"] == right["confirmed_category"]
    ):
        return result("suggested", "Même action enregistrée, résultat confirmé commun et formulations proches.")

    return result(
        "review_required",
        "Formulations proches, mais leur équivalence n’est pas confirmée.",
    )
