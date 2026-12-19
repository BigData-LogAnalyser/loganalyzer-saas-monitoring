"""Évaluer une politique figée sur un nouveau jeu synthétique."""

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys

import joblib
import numpy as np
from scipy.sparse import csr_matrix, hstack
from sentence_transformers import SentenceTransformer

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ml.log_decision import analyze_log  # noqa: E402 - import après préparation de sys.path
from ml.text import normalize_message  # noqa: E402 - import après préparation de sys.path


BASE = Path.home() / ".local/state/loganalyzer/ml"

KNOWN = {
    "auth_success": [
        "Les identifiants sont corrects, l'utilisateur entre dans son espace",
        "La tentative d'authentification aboutit à une session active",
    ],
    "auth_failure": [
        "Le mot de passe incorrect empêche l'utilisateur de se connecter",
        "La tentative d'authentification est rejetée et aucune session n'est créée",
    ],
    "notification_success": [
        "Le service confirme que la notification a atteint son destinataire",
        "La remise de la notification est achevée avec succès",
    ],
    "notification_failure": [
        "La remise de la notification est impossible en raison d'une erreur",
        "Le service d'envoi a échoué à transmettre la notification",
    ],
    "notification_pending": [
        "La notification reste en file avant sa transmission",
        "Le message de notification est conservé jusqu'à son envoi programmé",
    ],
    "sql_normal": [
        "Le délai mesuré pour la lecture SQL reste conforme à la référence",
        "La requête de base de données s'exécute avec une latence normale",
    ],
    "sql_slow": [
        "La latence mesurée pour la lecture SQL excède fortement la référence",
        "La requête de base de données prend un temps anormalement long",
    ],
    "sql_cancelled": [
        "La requête de base de données est interrompue à la demande du client",
        "Le demandeur annule volontairement l'opération SQL en cours",
    ],
    "sql_failure": [
        "Une erreur de syntaxe provoque l'échec de l'opération SQL",
        "Le serveur de base de données ne parvient pas à traiter la requête",
    ],
    "report_ready": [
        "La préparation du rapport est achevée, son fichier peut être récupéré",
        "Le rapport finalisé est accessible dans l'espace de téléchargement",
    ],
    "report_pending": [
        "Le service travaille encore à la production du rapport",
        "Le fichier du rapport n'est pas finalisé car sa génération continue",
    ],
    "report_failure": [
        "La production du rapport ne peut pas aboutir à cause d'une erreur",
        "Le service a rencontré un échec pendant la génération du document de rapport",
    ],
    "connector_success": [
        "Le connecteur échange normalement avec le serveur distant",
        "La liaison externe du connecteur a été établie avec succès",
    ],
    "connector_retry": [
        "Le connecteur effectuera un autre essai pour joindre le serveur",
        "Une tentative supplémentaire de communication externe est planifiée",
    ],
    "connector_disabled": [
        "Un administrateur a coupé volontairement la liaison du connecteur",
        "Les échanges externes du connecteur sont désactivés par configuration",
    ],
}

# Ces comportements ne font pas partie des quinze catégories apprises.
UNKNOWN = [
    ("cache_eviction", "Le cache a évincé plusieurs entrées anciennes"),
    ("cache_warmup", "Le préchargement du cache est en cours"),
    ("replication_lag", "Le réplica présente un retard de synchronisation"),
    ("replication_success", "La réplication des données est terminée"),
    ("deployment_rollback", "Le déploiement a été annulé au profit de la version précédente"),
    ("key_rotation", "La clé de chiffrement vient d'être renouvelée"),
    ("dns_changed", "L'adresse DNS du service a été modifiée"),
    ("resource_scaled", "Le nombre d'instances du service a été augmenté"),
    ("notification_read", "Le destinataire a ouvert et lu la notification"),
    ("report_shared", "Le propriétaire a partagé son rapport avec un collègue"),
    ("sql_plan", "Le plan d'exécution SQL a été affiché sans exécuter la requête"),
    ("connector_configured", "L'adresse cible du connecteur a été reconfigurée"),
]


def save_json(path, value):
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def gap(model, features):
    probabilities = np.sort(model.predict_proba(features), axis=1)
    return probabilities[:, -1] - probabilities[:, -2]


def read_jsonl(path):
    with path.open(encoding="utf-8") as source:
        return [json.loads(line) for line in source if line.strip()]


def main():
    destination = BASE / "reports/nlp-balanced-final-v1"
    if destination.exists():
        raise SystemExit(
            "Ce test possède déjà un rapport : aucun résultat remplacé."
        )

    model_path = BASE / "models/nlp-balanced-v1/classifier.joblib"
    calibration_path = (
        BASE / "reports"
        / "nlp-balanced-rejection-20261218T202630319208Z"
        / "comparison.json"
    )
    calibration = json.loads(
        calibration_path.read_text(encoding="utf-8")
    )
    if digest(model_path) != calibration["classifier_sha256"]:
        raise SystemExit("Le classificateur a changé depuis la calibration.")

    policy = calibration["candidate_policy"]
    expected_policy = (0.70, 0.0, 0.20)
    actual_policy = (
        policy["similarity_threshold"],
        policy["topic_margin_threshold"],
        policy["result_margin_threshold"],
    )
    if actual_policy != expected_policy:
        raise SystemExit("Politique différente de celle annoncée : arrêt.")

    corpus = BASE / "data/nlp-balanced-v1"
    train = read_jsonl(corpus / "train.jsonl")
    train_truth = read_jsonl(corpus / "train-truth.jsonl")
    if len(train) != len(train_truth):
        raise SystemExit("Apprentissage mal aligné.")
    for number, row in enumerate(train_truth, start=1):
        if row["source_line"] != number:
            raise SystemExit("Ordre d'apprentissage incorrect.")

    cases = [
        {"category": category, "message": message, "known": True}
        for category, messages in KNOWN.items() for message in messages
    ]
    cases.extend(
        {"category": category, "message": message, "known": False}
        for category, message in UNKNOWN
    )

    used_forms = {
        normalize_message(row["message"])
        for split in ("train", "validation")
        for row in read_jsonl(corpus / f"{split}.jsonl")
    }
    test_forms = [normalize_message(row["message"]) for row in cases]
    if len(set(test_forms)) != len(test_forms):
        raise SystemExit("Doublon dans le test.")
    if set(test_forms) & used_forms:
        raise SystemExit("Formulation du test déjà présente dans le corpus.")

    # Enregistrer le plan et la politique avant de calculer les prédictions.
    destination.mkdir(parents=True, exist_ok=False)
    save_json(destination / "test-plan.json", cases)
    save_json(destination / "frozen-policy.json", {
        "policy": policy,
        "classifier_sha256": digest(model_path),
        "calibration_sha256": digest(calibration_path),
        "test_script_sha256": digest(Path(__file__)),
    })

    model = joblib.load(model_path)
    encoder = SentenceTransformer(
        str(BASE / "models/semantic-encoder-check"), device="cpu"
    )
    train_vectors = encoder.encode(
        [normalize_message(row["message"]) for row in train],
        normalize_embeddings=True,
        convert_to_numpy=True,
    )
    vectors = encoder.encode(
        test_forms, normalize_embeddings=True, convert_to_numpy=True
    )
    features = hstack([
        csr_matrix(vectors),
        model["vectorizer"].transform(test_forms),
    ], format="csr")
    topics = model["topic_model"].predict(features)
    topic_gaps = gap(model["topic_model"], features)

    results = []
    for i, (case, topic) in enumerate(zip(cases, topics)):
        specialist = model["outcome_models"][topic]
        outcome = specialist.predict(features[i:i + 1])[0]
        category = model["category_for_pair"][(topic, outcome)]
        result_gap = float(gap(specialist, features[i:i + 1])[0])
        positions = [
            j for j, expected in enumerate(train_truth)
            if expected["category"] == category
        ]
        similarity = float(
            (vectors[i] @ train_vectors[positions].T).max()
        )
        accepted = (
            similarity >= policy["similarity_threshold"]
            and topic_gaps[i] >= policy["topic_margin_threshold"]
            and result_gap >= policy["result_margin_threshold"]
        )

        decision = analyze_log(
            {"message": case["message"],
             "event": {"dataset": "saas.application"}},
            model_category=category,
            rejection_reason=None if accepted else "frozen_policy_rejection",
        )
        results.append({
            **case,
            "proposed_category": category,
            "similarity": similarity,
            "topic_margin": float(topic_gaps[i]),
            "result_margin": result_gap,
            "accepted_proposal": bool(accepted),
            "hybrid_decision": decision,
        })

    known = [row for row in results if row["known"]]
    unknown = [row for row in results if not row["known"]]
    correct = sum(
        row["accepted_proposal"]
        and row["proposed_category"] == row["category"] for row in known
    )
    wrong = sum(
        row["accepted_proposal"]
        and row["proposed_category"] != row["category"] for row in known
    )
    rejected = sum(not row["accepted_proposal"] for row in known)
    unknown_accepted = sum(row["accepted_proposal"] for row in unknown)
    accepted_total = correct + wrong + unknown_accepted

    metrics = {
        "known_total": len(known),
        "known_raw_correct": sum(
            row["proposed_category"] == row["category"] for row in known
        ),
        "known_correct_accepted": int(correct),
        "known_wrong_accepted": int(wrong),
        "known_rejected": int(rejected),
        "unknown_total": len(unknown),
        "unknown_accepted": int(unknown_accepted),
        "unknown_rejected": len(unknown) - int(unknown_accepted),
        "accepted_proposal_precision": (
            correct / accepted_total if accepted_total else None
        ),
        "known_correct_accepted_fraction": correct / len(known),
    }

    # Cas structurés séparés : les champs sont des fixtures explicites,
    # pas des champs déduits des réponses attendues du corpus textuel.
    structured_cases = [
        {
            "id": "auth-success",
            "document": {
                "message": "Contrôle utilisateur achevé",
                "event": {"category": ["authentication"], "outcome": "success"},
            },
            "expected": "auth_success",
        },
        {
            "id": "auth-failure",
            "document": {
                "message": "Contrôle utilisateur achevé",
                "event": {"category": ["authentication"], "outcome": "failure"},
            },
            "expected": "auth_failure",
        },
        {
            "id": "http-only",
            "document": {
                "message": "Réponse du serveur",
                "event": {"dataset": "saas.http"},
                "http": {"response": {"status_code": 200}},
            },
            "expected": None,
        },
        {
            "id": "conflicting-auth",
            "document": {
                "message": "Connexion refusée",
                "event": {"category": ["authentication"], "outcome": "success"},
            },
            "expected": None,
        },
        {
            "id": "database-success-not-proof-of-speed",
            "document": {
                "message": "Opération de base terminée",
                "event": {"dataset": "saas.database", "outcome": "success"},
            },
            "expected": None,
        },
        {
            "id": "http-error-not-auth-failure",
            "document": {
                "message": "Serveur indisponible",
                "event": {"dataset": "saas.http"},
                "http": {"response": {"status_code": 503}},
            },
            "expected": None,
        },
    ]
    structured_results = []
    for case in structured_cases:
        decision = analyze_log(case["document"])
        structured_results.append({
            **case,
            "decision": decision,
            "correct": decision["confirmed_category"] == case["expected"],
        })

    report = {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "text_metrics": metrics,
        "structured_checks_correct": sum(
            row["correct"] for row in structured_results
        ),
        "structured_checks_total": len(structured_results),
        "limitations": [
            "Nouveau test synthétique rédigé dans le même projet.",
            "Pas un audit indépendant ni une mesure sur des logs réels.",
            "Les contrôles structurés ne sont pas des performances ML.",
            "Les propositions acceptées ne sont pas des tags confirmés.",
            "Toute adaptation après examen impose un nouveau test.",
        ],
    }

    save_json(destination / "metrics.json", report)
    save_json(destination / "predictions.json", results)
    save_json(destination / "structured-checks.json", structured_results)

    proof = ROOT / "docs/ml/preuves/nlp"
    for name in (
        "test-plan.json", "frozen-policy.json", "metrics.json",
        "predictions.json", "structured-checks.json",
    ):
        (proof / f"balanced-final-{name}").write_text(
            (destination / name).read_text(encoding="utf-8"),
            encoding="utf-8",
        )

    print("\nTEST TEXTUEL — paramètres conservés")
    print(f"Classement brut des connus : {metrics['known_raw_correct']}/30")
    print(f"Connus corrects acceptés : {correct}/30")
    print(f"Connus incorrects acceptés : {wrong}")
    print(f"Connus rejetés : {rejected}")
    print(f"Inconnus acceptés : {unknown_accepted}/12")
    precision = metrics["accepted_proposal_precision"]
    print(
        "Précision des propositions acceptées : "
        + (f"{precision:.1%}" if precision is not None else "N/D")
    )

    print("\nERREURS ET REJETS SUR LES CONNUS")
    for row in known:
        if (
            not row["accepted_proposal"]
            or row["proposed_category"] != row["category"]
        ):
            action = row["proposed_category"] if row["accepted_proposal"] else "REJETÉ"
            print(f"{row['category']} → {action} | {row['message']}")

    print("\nINCONNUS ACCEPTÉS À TORT")
    for row in unknown:
        if row["accepted_proposal"]:
            print(f"{row['category']} → {row['proposed_category']}")

    print(
        "\nContrôles structurés : "
        f"{report['structured_checks_correct']}/{len(structured_results)}"
    )
    print(f"Rapport : {destination}")
    print("Aucun paramètre modifié. Aucun tag indexé.")


if __name__ == "__main__":
    main()
