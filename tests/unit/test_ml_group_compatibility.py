"""Ne pas confondre ressemblance, équivalence et résultats opposés."""
import pytest

from ml.group_compatibility import assess_pair


def document(message, outcome=None, service="demo-service"):
    event = {"dataset": "saas.application"}
    if outcome:
        event["category"] = ["authentication"]
        event["outcome"] = outcome
    return {"message": message, "service": {"name": service}, "event": event}


def test_same_form_with_different_users():
    result = assess_pair(
        document("Connexion refusée pour utilisateur=alice"),
        document("Connexion refusée pour utilisateur=bob"),
        0.95,
    )
    assert result["status"] == "same_template"
    assert result["automatic_merge"] is False


def test_opposite_results_remain_separate_despite_high_similarity():
    result = assess_pair(
        document("Connexion autorisée", "success"),
        document("Connexion refusée", "failure"),
        0.99,
    )
    assert result["status"] == "separate"


def test_compatible_reformulations_are_only_proposed():
    first = document("Connexion autorisée", "success")
    second = document("Authentification réussie", "success")
    first["event"]["action"] = "user_login"
    second["event"]["action"] = "user_login"
    result = assess_pair(first, second, 0.90)
    assert result["status"] == "suggested"
    assert result["automatic_merge"] is False


def test_high_similarity_without_evidence_requires_review():
    result = assess_pair(
        document("Traitement effectué"),
        document("Opération terminée"),
        0.99,
    )
    assert result["status"] == "review_required"


def test_different_services_remain_separate():
    result = assess_pair(
        document("Connexion autorisée", service="service-a"),
        document("Connexion autorisée", service="service-b"),
        1.0,
    )
    assert result["status"] == "separate"


def test_contradictory_information_requires_review():
    result = assess_pair(
        document("Connexion refusée", "success"),
        document("Connexion autorisée", "success"),
        0.99,
    )
    assert result["status"] == "review_required"


def test_low_similarity_does_not_propose_reformulation():
    result = assess_pair(
        document("Connexion autorisée", "success"),
        document("Authentification réussie", "success"),
        0.20,
    )
    assert result["status"] == "separate"


@pytest.mark.parametrize("value", [-1, 2, float("nan"), True])
def test_invalid_similarity_is_rejected(value):
    with pytest.raises(ValueError):
        assess_pair(document("Message"), document("Message"), value)


def test_same_category_without_action_is_not_enough():
    result = assess_pair(
        document("Connexion autorisée pour consulter un rapport"),
        document("Connexion autorisée pour supprimer un compte"),
        0.99,
        minimum_similarity=0.25,
    )
    assert result["status"] == "review_required"
    assert result["automatic_merge"] is False


def test_different_explicit_actions_remain_separate():
    first = document("Connexion autorisée", "success")
    second = document("Connexion autorisée", "success")
    first["event"]["action"] = "report_read"
    second["event"]["action"] = "account_delete"
    assert assess_pair(first, second, 1.0)["status"] == "separate"


def test_empty_action_does_not_confirm_equivalence():
    first = document("Connexion autorisée", "success")
    second = document("Authentification réussie", "success")
    first["event"]["action"] = " "
    second["event"]["action"] = " "
    assert assess_pair(first, second, 0.99)["status"] == "review_required"
