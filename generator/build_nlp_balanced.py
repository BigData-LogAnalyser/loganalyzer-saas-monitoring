"""Corpus NLP équilibré avec formulations contrastées.

Pour chaque catégorie :
- huit formulations d'apprentissage ;
- deux formulations de validation.

Les exemples servent au développement, pas à une évaluation finale.
"""

from collections import Counter
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import random
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "app"))

from ml.text import normalize_message  # noqa: E402 - import après préparation de sys.path
from validation import validate_event  # noqa: E402 - import après préparation de sys.path


BASE = (
    Path.home()
    / ".local/state/loganalyzer/ml/data/nlp-balanced-v1"
)

# Les deux dernières phrases de chaque liste sont réservées à la validation.
DATA = [
    ("auth_success", "authentication", "success", [
        "Connexion utilisateur autorisée",
        "Authentification réussie avec les identifiants fournis",
        "Ouverture de session acceptée",
        "L'identité de l'utilisateur est validée",
        "L'utilisateur a obtenu l'accès à son compte",
        "La vérification du mot de passe a réussi",
        "L'accès à la session est accordé",
        "La connexion de l'utilisateur s'est terminée avec succès",
        "Les informations de connexion permettent l'accès au compte",
        "Le contrôle d'identité est concluant, la session est établie",
    ]),
    ("auth_failure", "authentication", "failure", [
        "Connexion utilisateur refusée",
        "Authentification échouée avec les identifiants fournis",
        "Ouverture de session rejetée",
        "L'identité de l'utilisateur n'a pas été validée",
        "L'utilisateur n'a pas obtenu l'accès à son compte",
        "La vérification du mot de passe a échoué",
        "L'accès à la session n'est pas accordé",
        "La connexion de l'utilisateur s'est terminée sur un échec",
        "Les informations de connexion empêchent l'accès au compte",
        "Le contrôle d'identité est négatif, la session ne peut pas être établie",
    ]),
    ("notification_success", "notification", "success", [
        "La notification a été envoyée",
        "La livraison de la notification a réussi",
        "Le destinataire a reçu la notification",
        "La distribution de la notification est terminée",
        "L'envoi du message de notification est confirmé",
        "La notification est parvenue à son destinataire",
        "Le service confirme la réception de la notification",
        "La transmission de la notification s'est achevée avec succès",
        "Le message de notification a bien été remis",
        "La notification est livrée, aucune nouvelle livraison n'est nécessaire",
    ]),
    ("notification_failure", "notification", "failure", [
        "La notification n'a pas été envoyée",
        "La livraison de la notification a échoué",
        "Le destinataire n'a pas reçu la notification après l'échec d'envoi",
        "La distribution de la notification s'est arrêtée sur une erreur",
        "L'envoi du message de notification est rejeté",
        "La notification n'est pas parvenue à son destinataire à cause d'une erreur",
        "Le service signale un échec de livraison de la notification",
        "La transmission de la notification s'est achevée sur un échec",
        "Le message de notification n'a pas pu être remis",
        "Une erreur empêche définitivement la livraison de la notification",
    ]),
    ("notification_pending", "notification", "pending", [
        "La notification attend son envoi",
        "La livraison de la notification est programmée",
        "La notification est placée dans la file d'attente",
        "La distribution de la notification n'a pas encore commencé",
        "L'envoi du message de notification est prévu plus tard",
        "La notification sera transmise à l'heure programmée",
        "Le service conserve la notification en attente de livraison",
        "La transmission de la notification est différée",
        "Le message de notification attend le prochain passage du service",
        "La notification est préparée mais son envoi reste à effectuer",
    ]),
    ("sql_normal", "database", "normal", [
        "La requête SQL répond rapidement",
        "La durée d'exécution SQL est normale",
        "La lecture de la base respecte le délai habituel",
        "Le traitement SQL se termine sans lenteur",
        "La base retourne le résultat dans le temps prévu",
        "Le temps de réponse de la requête SQL est acceptable",
        "L'exécution SQL reste dans les limites de durée attendues",
        "La requête vers la base ne présente aucun ralentissement",
        "La mesure du temps SQL correspond au fonctionnement normal",
        "La base a répondu dans le délai de référence",
    ]),
    ("sql_slow", "database", "slow", [
        "La requête SQL répond lentement",
        "La durée d'exécution SQL est anormalement élevée",
        "La lecture de la base dépasse le délai habituel",
        "Le traitement SQL présente une lenteur",
        "La base retourne le résultat après un temps excessif",
        "Le temps de réponse de la requête SQL est trop long",
        "L'exécution SQL dépasse les limites de durée attendues",
        "La requête vers la base présente un ralentissement",
        "La mesure du temps SQL révèle une dégradation de la durée",
        "La base a répondu au-delà du délai de référence",
    ]),
    ("sql_cancelled", "database", "cancelled", [
        "La requête SQL a été annulée par l'utilisateur",
        "L'exécution SQL est interrompue sur demande",
        "La lecture de la base a été arrêtée volontairement",
        "Le traitement SQL est annulé avant sa fin",
        "L'utilisateur a demandé l'arrêt de sa requête vers la base",
        "La requête SQL ne continue pas après l'ordre d'annulation",
        "La base a pris en compte la demande d'interruption",
        "L'exécution de la requête SQL est stoppée par son auteur",
        "Le demandeur a mis fin au traitement SQL",
        "L'ordre d'annuler la requête de base de données a été appliqué",
    ]),
    ("sql_failure", "database", "failure", [
        "La requête SQL a échoué",
        "L'exécution SQL se termine sur une erreur",
        "La lecture de la base est impossible à cause d'une erreur",
        "Le traitement SQL n'a pas réussi",
        "La base signale une erreur lors de la requête",
        "La requête SQL est rejetée à cause d'une syntaxe invalide",
        "L'accès aux données échoue pendant l'exécution SQL",
        "Une erreur empêche la requête de base de données d'aboutir",
        "Le traitement de la requête SQL se solde par un échec",
        "La base ne peut pas exécuter la requête à cause d'une erreur technique",
    ]),
    ("report_ready", "report", "ready", [
        "Le rapport est prêt",
        "La génération du rapport est terminée",
        "Le rapport est disponible au téléchargement",
        "La création du rapport a réussi",
        "Le document du rapport peut être consulté",
        "Le service a terminé la préparation du rapport",
        "Le rapport demandé est maintenant accessible",
        "Le fichier du rapport a été produit avec succès",
        "La production du rapport est achevée et son résultat est disponible",
        "Le document de synthèse demandé est prêt à être ouvert",
    ]),
    ("report_pending", "report", "pending", [
        "Le rapport est en préparation",
        "La génération du rapport est en cours",
        "Le rapport n'est pas encore disponible au téléchargement",
        "La création du rapport continue",
        "Le document du rapport attend la fin de sa préparation",
        "Le service n'a pas encore terminé la préparation du rapport",
        "Le rapport demandé sera accessible après la fin du traitement",
        "Le fichier du rapport est toujours en cours de production",
        "La production du rapport se poursuit, son résultat reste indisponible",
        "Le document de synthèse demandé attend encore d'être finalisé",
    ]),
    ("report_failure", "report", "failure", [
        "La génération du rapport a échoué",
        "La création du rapport est arrêtée sur une erreur",
        "Le rapport ne peut pas être produit",
        "Le traitement du rapport s'est terminé sans succès",
        "Une erreur empêche la préparation du rapport",
        "Le service signale un échec de fabrication du rapport",
        "Le rapport demandé n'a pas pu être généré",
        "La production du fichier de rapport rencontre une erreur bloquante",
        "La préparation du document de synthèse s'est soldée par un échec",
        "La construction du rapport a été interrompue par une erreur technique",
    ]),
    ("connector_success", "connector", "success", [
        "Le connecteur a établi la liaison distante",
        "La connexion au service externe a réussi",
        "Le service distant est joignable par le connecteur",
        "La communication du connecteur fonctionne",
        "La liaison avec le serveur externe est opérationnelle",
        "Le connecteur reçoit les réponses du service distant",
        "La connexion entre les deux services est établie",
        "Le connecteur communique correctement avec le système externe",
        "Le service externe répond normalement au connecteur",
        "La liaison interservices est active et utilisable",
    ]),
    ("connector_retry", "connector", "retry", [
        "Le connecteur va retenter la liaison distante",
        "La connexion au service externe sera réessayée",
        "Le connecteur prévoit une nouvelle tentative",
        "La communication du connecteur doit être relancée",
        "Un nouvel essai de liaison avec le serveur externe est programmé",
        "Le connecteur attend avant de réessayer le service distant",
        "La connexion entre les deux services fera l'objet d'une nouvelle tentative",
        "Le connecteur recommencera la communication avec le système externe",
        "Le système prévoit de joindre une nouvelle fois le service distant",
        "La liaison interservices nécessite une tentative supplémentaire",
    ]),
    ("connector_disabled", "connector", "disabled", [
        "Le connecteur est désactivé",
        "La connexion au service externe est désactivée par configuration",
        "Le connecteur est arrêté volontairement",
        "La communication du connecteur est suspendue par un administrateur",
        "La liaison avec le serveur externe a été désactivée",
        "Le connecteur ne doit plus contacter le service distant",
        "La connexion entre les deux services est volontairement coupée",
        "Le connecteur reste désactivé jusqu'à sa réactivation",
        "Le système interdit désormais les échanges du connecteur externe",
        "La liaison interservices est hors service par décision administrative",
    ]),
]

# Ensemble de développement pour le rejet, pas test final.
UNKNOWN = [
    ("payment_success", "Le paiement a été confirmé par la banque"),
    ("payment_failure", "La banque a refusé le paiement"),
    ("backup_success", "La sauvegarde du serveur est terminée"),
    ("backup_failure", "La sauvegarde du serveur a échoué"),
    ("certificate_expired", "Le certificat TLS a dépassé sa date de validité"),
    ("disk_full", "Le disque ne possède plus d'espace libre"),
    ("account_locked", "Le compte a été verrouillé par un administrateur"),
    ("session_expired", "La session a expiré après une longue inactivité"),
    ("notification_deleted", "La notification a été supprimée de l'historique"),
    ("report_deleted", "Le rapport a été effacé par son propriétaire"),
    ("database_migration", "Le schéma de la base de données a été migré"),
    ("connector_updated", "La version logicielle du connecteur a été mise à jour"),
]


def save_json(path, value):
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def write_split(split, rows, seed):
    rows = list(rows)
    random.Random(seed).shuffle(rows)
    events = []
    truth = []
    start = datetime(2026, 12, 18, tzinfo=timezone.utc)

    for number, row in enumerate(rows, start=1):
        event = {
            "timestamp": (
                start + timedelta(seconds=number)
            ).isoformat().replace("+00:00", "Z"),
            "level": "INFO",
            "service": "nlp-demo-service",
            "message": row["message"],
            "event_type": "application",
        }
        errors = validate_event(event)
        if errors:
            raise SystemExit(f"Événement invalide : {errors}")

        events.append(event)
        truth.append({
            "source_line": number,
            "category": row["category"],
            "topic": row["topic"],
            "result": row["result"],
            "known_type": row["known_type"],
        })

    for suffix, values in (("", events), ("-truth", truth)):
        (BASE / f"{split}{suffix}.jsonl").write_text(
            "".join(
                json.dumps(value, ensure_ascii=False) + "\n"
                for value in values
            ),
            encoding="utf-8",
        )

    print(
        f"{split} : {len(events)} messages ; "
        f"{sum(row['known_type'] for row in truth)} connus ; "
        f"{sum(not row['known_type'] for row in truth)} inconnus"
    )


def main():
    if BASE.exists():
        raise SystemExit("Corpus déjà présent : aucun remplacement.")

    training = []
    validation = []
    taxonomy = {}

    for category, topic, result, messages in DATA:
        if len(messages) != 10:
            raise SystemExit(f"Dix formulations attendues : {category}")
        taxonomy[category] = {"topic": topic, "result": result}

        for position, message in enumerate(messages):
            row = {
                "category": category,
                "topic": topic,
                "result": result,
                "message": message,
                "known_type": True,
            }
            (training if position < 8 else validation).append(row)

    for category, message in UNKNOWN:
        validation.append({
            "category": category,
            "topic": None,
            "result": None,
            "message": message,
            "known_type": False,
        })

    train_forms = [normalize_message(row["message"]) for row in training]
    validation_forms = [
        normalize_message(row["message"]) for row in validation
    ]
    if len(set(train_forms)) != len(train_forms):
        raise SystemExit("Doublon d'apprentissage après normalisation.")
    if len(set(validation_forms)) != len(validation_forms):
        raise SystemExit("Doublon de validation après normalisation.")
    if set(train_forms) & set(validation_forms):
        raise SystemExit("Chevauchement apprentissage/validation.")

    counts = Counter(row["category"] for row in training)
    if set(counts.values()) != {8}:
        raise SystemExit("Apprentissage non équilibré.")

    BASE.mkdir(parents=True, exist_ok=False)
    write_split("train", training, seed=3901)
    write_split("validation", validation, seed=3902)

    save_json(BASE / "manifest.json", {
        "version": "nlp-balanced-v1",
        "purpose": "training_and_development_validation",
        "categories": taxonomy,
        "training_counts": dict(counts),
        "generator_sha256": hashlib.sha256(
            Path(__file__).read_bytes()
        ).hexdigest(),
        "files_sha256": {
            path.name: hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(BASE.glob("*.jsonl"))
        },
        "limitations": [
            "Corpus synthétique rédigé pour le développement.",
            "Des formulations et erreurs ont déjà été discutées auparavant.",
            "La séparation des phrases ne garantit pas une indépendance sémantique.",
            "Les sujets sont équilibrés dans le même sujet, pas tous entre eux.",
            "Les messages ne contiennent pas encore toutes les variantes réelles.",
            "Le test final indépendant reste à préparer.",
        ],
    })

    print("Équilibre : 8 formulations pour chacune des 15 catégories.")
    print("Doublons et chevauchements normalisés : aucun.")
    print(f"Corpus : {BASE}")
    print("Aucun ancien corpus remplacé. Aucun apprentissage lancé.")


if __name__ == "__main__":
    main()
