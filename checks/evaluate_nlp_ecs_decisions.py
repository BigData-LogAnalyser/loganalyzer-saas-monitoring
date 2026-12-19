"""Évaluer la décision hybride sur des exemples ECS supplémentaires."""

from datetime import datetime, timezone
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ml.log_decision import analyze_log  # noqa: E402 - import après préparation de sys.path


CASES = [
    {
        "id": "structured-auth-success",
        "document": {
            "message": "Vérification des identifiants terminée",
            "event": {
                "category": ["authentication"],
                "outcome": "success",
            },
        },
        "suggestion": "auth_failure",
        "expected": {
            "topic": "authentication",
            "outcome": "success",
            "confirmed_category": "auth_success",
            "decision": "confirmed_by_explicit_evidence",
        },
    },
    {
        "id": "structured-auth-failure",
        "document": {
            "message": "Contrôle de session terminé",
            "event": {
                "category": ["authentication"],
                "outcome": "failure",
            },
        },
        "suggestion": "auth_success",
        "expected": {
            "topic": "authentication",
            "outcome": "failure",
            "confirmed_category": "auth_failure",
            "decision": "confirmed_by_explicit_evidence",
        },
    },
    {
        "id": "text-auth-success",
        "document": {
            "message": "Authentification acceptée pour utilisateur=demo42",
        },
        "suggestion": "auth_failure",
        "expected": {
            "topic": "authentication",
            "outcome": "success",
            "confirmed_category": "auth_success",
            "decision": "confirmed_by_explicit_evidence",
        },
    },
    {
        "id": "text-auth-failure",
        "document": {
            "message": "Accès interdit pour utilisateur=demo43",
        },
        "suggestion": "auth_success",
        "expected": {
            "topic": "authentication",
            "outcome": "failure",
            "confirmed_category": "auth_failure",
            "decision": "confirmed_by_explicit_evidence",
        },
    },
    {
        "id": "structured-text-disagreement",
        "document": {
            "message": "Authentification rejetée",
            "event": {
                "category": ["authentication"],
                "outcome": "success",
            },
        },
        "suggestion": "auth_success",
        "expected": {
            "outcome": "unknown",
            "confirmed_category": None,
            "decision": "review_required",
        },
    },
    {
        "id": "ambiguous-negation",
        "document": {"message": "Accès non refusé"},
        "suggestion": "auth_success",
        "expected": {
            "confirmed_category": None,
            "decision": "review_required",
        },
    },
    {
        "id": "http-success-not-business-success",
        "document": {
            "message": "Requête reçue, traitement métier en attente",
            "event": {"dataset": "saas.http"},
            "http": {"response": {"status_code": 202}},
        },
        "suggestion": "report_ready",
        "expected": {
            "topic": "http",
            "outcome": "unknown",
            "confirmed_category": None,
            "decision": "suggestion_only",
            "http_status_class": "2xx",
        },
    },
    {
        "id": "http-business-failure",
        "document": {
            "message": "Traitement métier échoué",
            "event": {
                "dataset": "saas.http",
                "outcome": "failure",
            },
            "http": {"response": {"status_code": 200}},
        },
        "suggestion": "report_ready",
        "expected": {
            "topic": "http",
            "outcome": "failure",
            "confirmed_category": None,
            "http_status_class": "2xx",
        },
    },
    {
        "id": "database-duration-not-interpreted-as-outcome",
        "document": {
            "message": "Lecture de la base achevée",
            "event": {
                "dataset": "saas.database",
                "duration": 2_000_000_000,
                "outcome": "success",
            },
        },
        "suggestion": "sql_slow",
        "expected": {
            "topic": "database",
            "outcome": "success",
            "confirmed_category": None,
            "decision": "suggestion_only",
        },
    },
    {
        "id": "unfamiliar-message-without-rejection",
        "document": {
            "message": "Rotation de la clé de chiffrement programmée",
        },
        "suggestion": "connector_retry",
        "expected": {
            "topic": "unknown",
            "confirmed_category": None,
            "decision": "suggestion_only",
        },
    },
    {
        "id": "unfamiliar-message-with-rejection",
        "document": {
            "message": "Synchronisation des horloges interrompue",
        },
        "suggestion": "sql_slow",
        "rejection_reason": "simulated_rejection_for_policy_test",
        "expected": {
            "confirmed_category": None,
            "decision": "unknown_candidate",
        },
    },
    {
        "id": "missing-information",
        "document": {"message": "Opération en cours"},
        "suggestion": None,
        "expected": {
            "outcome": "unknown",
            "confirmed_category": None,
            "decision": "undetermined",
        },
    },
]


def main():
    results = []
    passed = 0

    for case in CASES:
        decision = analyze_log(
            case["document"],
            model_category=case["suggestion"],
            rejection_reason=case.get("rejection_reason"),
        )
        differences = {
            key: {
                "expected": expected,
                "actual": decision.get(key),
            }
            for key, expected in case["expected"].items()
            if decision.get(key) != expected
        }
        passed += int(not differences)
        results.append({
            "case": case,
            "result": decision,
            "differences": differences,
        })
        label = "OK" if not differences else "À EXAMINER"
        print(
            f"{label} — {case['id']} : "
            f"{decision['decision']} / {decision['confirmed_category']}"
        )

    confirmed = sum(
        row["result"]["confirmed_category"] is not None for row in results
    )
    report = {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "cases": len(CASES),
        "matching_expected_behavior": passed,
        "confirmed_categories": confirmed,
        "without_confirmed_category": len(CASES) - confirmed,
        "scope": "Vérification fonctionnelle synthétique de la politique ECS",
        "limitations": [
            "Les attentes vérifient le contrat de décision.",
            "Ce résultat ne mesure pas une performance générale du NLP.",
            "Le rejet d'un exemple est simulé, pas calculé par un détecteur.",
            "La couverture des catégories reste partielle.",
        ],
    }

    proof = ROOT / "docs/ml/preuves/nlp"
    proof.mkdir(parents=True, exist_ok=True)
    for filename, value in (
        ("ecs-policy-evaluation.json", report),
        ("ecs-policy-cases.json", results),
    ):
        (proof / filename).write_text(
            json.dumps(value, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    print(f"\nComportements conformes : {passed}/{len(CASES)}")
    print(f"Catégories confirmées : {confirmed}")
    print(f"Sans catégorie confirmée : {len(CASES) - confirmed}")
    print("Aucun modèle modifié. Aucun document indexé.")

    if passed != len(CASES):
        raise SystemExit("Examiner les différences avant de poursuivre.")


if __name__ == "__main__":
    main()
