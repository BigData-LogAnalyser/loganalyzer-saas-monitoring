"""Préparer un corpus de développement NLP plus varié."""

from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path

from ml.text import normalize_message


BASE = Path.home() / ".local/state/loganalyzer/ml/data/nlp-v2"

# Chaque catégorie possède un sujet et un résultat distincts.
CATEGORIES = {
    "auth_success": ("authentication", "success"),
    "auth_failure": ("authentication", "failure"),
    "notification_failure": ("notification", "failure"),
    "sql_slow": ("database", "slow"),
    "report_ready": ("report", "ready"),
    "connector_retry": ("connector", "retry"),
}

TRAIN = {
    "auth_success": [
        "Connexion autorisée",
        "Authentification réussie",
        "Session ouverte avec succès",
        "Les identifiants ont été acceptés",
        "L'utilisateur est connecté",
        "Ouverture de session autorisée",
    ],
    "auth_failure": [
        "Connexion non autorisée",
        "Authentification échouée",
        "Impossible d'ouvrir la session",
        "Les identifiants ont été refusés",
        "L'utilisateur ne peut pas se connecter",
        "Ouverture de session interdite",
    ],
    "notification_failure": [
        "La notification n'a pas été envoyée",
        "Échec de livraison de la notification",
        "Le destinataire n'a pas reçu le message",
        "L'envoi de la notification est impossible",
        "La transmission du message a échoué",
        "Notification rejetée par le service d'envoi",
    ],
    "sql_slow": [
        "La requête SQL est lente",
        "Le temps de réponse SQL est excessif",
        "L'exécution SQL dure trop longtemps",
        "La lecture dans la base dépasse la durée habituelle",
        "La requête vers la base présente un ralentissement",
        "Traitement SQL anormalement long",
    ],
    "report_ready": [
        "Le rapport est disponible",
        "La création du rapport est terminée",
        "Le rapport peut être téléchargé",
        "La génération du rapport a réussi",
        "Le document du rapport est prêt",
        "Le rapport demandé est maintenant consultable",
    ],
    "connector_retry": [
        "Une nouvelle tentative vers le connecteur est prévue",
        "La connexion au service externe sera réessayée",
        "Relancer la connexion au connecteur",
        "Une reconnexion au service distant est programmée",
        "Le connecteur va tenter une nouvelle connexion",
        "Nouvel essai de liaison avec le service externe",
    ],
}

VALIDATION = {
    "auth_success": [
        "Le contrôle des identifiants permet maintenant la connexion",
        "L'accès à la session vient d'être accordé",
    ],
    "auth_failure": [
        "Le contrôle des identifiants empêche la connexion",
        "L'accès à la session vient d'être rejeté",
    ],
    "notification_failure": [
        "Le service n'a pas réussi à distribuer la notification",
        "La notification reste non livrée après une erreur d'envoi",
    ],
    "sql_slow": [
        "La base répond trop lentement à cette requête",
        "Une durée d'exécution inhabituellement élevée affecte le SQL",
    ],
    "report_ready": [
        "La fabrication du rapport est achevée et son fichier est accessible",
        "Le résultat du rapport est prêt à être consulté",
    ],
    "connector_retry": [
        "Le système prévoit de joindre encore une fois le connecteur",
        "La liaison distante doit faire l'objet d'un nouvel essai",
    ],
}

# Types inconnus pour les six catégories ci-dessus.
# Ils servent au réglage du rejet, pas à l'apprentissage des six classes.
UNKNOWN = [
    ("notification_success", "notification", "success",
     "La notification a été transmise correctement"),
    ("notification_pending", "notification", "pending",
     "La notification est programmée pour demain"),
    ("sql_normal", "database", "normal",
     "La requête SQL répond rapidement"),
    ("sql_cancelled", "database", "cancelled",
     "L'exécution SQL a été annulée par son auteur"),
    ("report_failure", "report", "failure",
     "La fabrication du rapport s'est arrêtée sur une erreur"),
    ("connector_disabled", "connector", "disabled",
     "Le connecteur est désactivé jusqu'à nouvel ordre"),
    ("session_expired", "authentication", "expired",
     "La session est arrivée à expiration"),
    ("account_locked", "authentication", "locked",
     "Le compte est verrouillé et nécessite une intervention"),
    ("backup_failure", "backup", "failure",
     "La copie de sauvegarde n'a pas pu être terminée"),
    ("certificate_expired", "security", "expired",
     "Le certificat du serveur est périmé"),
]


def save_json(path, value):
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def build_rows(definitions):
    rows = []
    for category, messages in definitions.items():
        topic, result = CATEGORIES[category]
        rows.extend(
            (category, topic, result, message, True)
            for message in messages
        )
    return rows


def write_split(folder, split, rows):
    start = datetime(2026, 12, 1, tzinfo=timezone.utc)
    events = []
    truth = []

    for number, (category, topic, result, message, known) in enumerate(
        rows, start=1
    ):
        events.append({
            "timestamp": (
                start + timedelta(seconds=number)
            ).isoformat().replace("+00:00", "Z"),
            "level": "INFO",
            "service": "nlp-demo-service",
            "message": message,
            "event_type": "application",
        })
        truth.append({
            "source_line": number,
            "category": category,
            "topic": topic,
            "result": result,
            "known_type": known,
        })

    for suffix, values in (("", events), ("-truth", truth)):
        path = folder / f"{split}{suffix}.jsonl"
        path.write_text(
            "".join(
                json.dumps(row, ensure_ascii=False) + "\n"
                for row in values
            ),
            encoding="utf-8",
        )

    print(
        f"{split} : {len(events)} messages, "
        f"{sum(row['known_type'] for row in truth)} connus, "
        f"{sum(not row['known_type'] for row in truth)} inconnus"
    )


def main():
    if BASE.exists():
        raise SystemExit("nlp-v2 existe déjà : aucun fichier remplacé.")

    training = build_rows(TRAIN)
    validation = build_rows(VALIDATION)
    validation.extend(
        (category, topic, result, message, False)
        for category, topic, result, message in UNKNOWN
    )

    train_forms = {
        normalize_message(row[3]) for row in training
    }
    validation_forms = {
        normalize_message(row[3]) for row in validation
    }
    if train_forms & validation_forms:
        raise SystemExit("Formulation partagée entre apprentissage et validation.")

    # Vérifier aussi le contrat d'événement utilisé par LogAnalyzer.
    sys_app = Path(__file__).resolve().parents[1] / "app"
    import sys
    sys.path.insert(0, str(sys_app))
    from validation import validate_event

    for row in training + validation:
        event = {
            "timestamp": "2026-12-01T00:00:00Z",
            "level": "INFO",
            "service": "nlp-demo-service",
            "message": row[3],
            "event_type": "application",
        }
        if validate_event(event):
            raise SystemExit("Événement non conforme au contrat.")

    BASE.mkdir(parents=True, exist_ok=False)
    write_split(BASE, "train", training)
    write_split(BASE, "validation", validation)

    files = {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(BASE.glob("*.jsonl"))
    }
    save_json(BASE / "manifest.json", {
        "version": "nlp-v2-development",
        "purpose": "training_and_development_validation",
        "categories": {
            category: {"topic": topic, "result": result}
            for category, (topic, result) in CATEGORIES.items()
        },
        "files_sha256": files,
        "limitations": [
            "Petit corpus synthétique de développement.",
            "Certaines formulations proviennent de diagnostics antérieurs.",
            "Aucune performance finale ne doit être calculée sur ce corpus.",
            "Le test final indépendant reste à préparer.",
        ],
    })
    print(f"Corpus conservé : {BASE}")
    print("Aucun modèle entraîné ou remplacé.")


if __name__ == "__main__":
    main()
