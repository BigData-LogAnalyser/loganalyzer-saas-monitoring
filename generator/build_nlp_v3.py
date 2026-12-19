"""Corpus contrasté : plusieurs résultats pour chaque sujet."""

from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "app"))

from ml.text import normalize_message  # noqa: E402 - import après préparation de sys.path
from validation import validate_event  # noqa: E402 - import après préparation de sys.path


BASE = Path.home() / ".local/state/loganalyzer/ml/data/nlp-v3"

# Trois formulations d'apprentissage et une de validation par catégorie.
# La dernière formulation est toujours réservée à la validation.
DEFINITIONS = [
    ("auth_success", "authentication", "success", [
        "Connexion autorisée",
        "Authentification réussie",
        "Ouverture de session acceptée",
        "L'identité a été vérifiée et la connexion est accordée",
    ]),
    ("auth_failure", "authentication", "failure", [
        "Connexion non autorisée",
        "Authentification échouée",
        "Ouverture de session refusée",
        "L'identité n'a pas été validée et la connexion est rejetée",
    ]),
    ("notification_success", "notification", "success", [
        "La notification a été envoyée",
        "Livraison de la notification réussie",
        "Le destinataire a reçu la notification",
        "La distribution de la notification est confirmée",
    ]),
    ("notification_failure", "notification", "failure", [
        "La notification n'a pas été envoyée",
        "Livraison de la notification échouée",
        "Le destinataire n'a pas reçu la notification",
        "Une erreur a empêché la distribution de la notification",
    ]),
    ("notification_pending", "notification", "pending", [
        "La notification est en attente",
        "L'envoi de la notification est programmé",
        "La notification sera envoyée plus tard",
        "La notification attend son tour dans la file d'envoi",
    ]),
    ("sql_normal", "database", "normal", [
        "La requête SQL est rapide",
        "La durée de la requête SQL est normale",
        "La base répond sans lenteur",
        "Le traitement SQL respecte le temps de réponse habituel",
    ]),
    ("sql_slow", "database", "slow", [
        "La requête SQL est lente",
        "La durée de la requête SQL est excessive",
        "La base répond avec une lenteur",
        "Le traitement SQL dépasse le temps de réponse habituel",
    ]),
    ("sql_cancelled", "database", "cancelled", [
        "La requête SQL a été annulée",
        "Exécution SQL interrompue sur demande",
        "L'utilisateur a annulé la lecture de la base",
        "Le traitement SQL a été stoppé volontairement",
    ]),
    ("sql_failure", "database", "failure", [
        "La requête SQL a échoué",
        "Erreur pendant l'exécution SQL",
        "La lecture de la base est impossible",
        "Le traitement SQL s'est terminé sur une erreur",
    ]),
    ("report_ready", "report", "ready", [
        "Le rapport est prêt",
        "La génération du rapport est terminée",
        "Le rapport est disponible au téléchargement",
        "Le document demandé peut maintenant être consulté",
    ]),
    ("report_pending", "report", "pending", [
        "Le rapport est en préparation",
        "La génération du rapport est en cours",
        "Le rapport n'est pas encore disponible",
        "La fabrication du document demandé continue",
    ]),
    ("report_failure", "report", "failure", [
        "La génération du rapport a échoué",
        "Le rapport ne peut pas être produit",
        "Erreur pendant la création du rapport",
        "La fabrication du document demandé a rencontré un échec",
    ]),
    ("connector_success", "connector", "success", [
        "Le connecteur est connecté",
        "La connexion au service externe a réussi",
        "La liaison du connecteur est établie",
        "La communication avec le service distant fonctionne",
    ]),
    ("connector_retry", "connector", "retry", [
        "Le connecteur va réessayer",
        "La connexion au service externe sera retentée",
        "Une nouvelle tentative du connecteur est programmée",
        "La communication distante nécessite un nouvel essai",
    ]),
    ("connector_disabled", "connector", "disabled", [
        "Le connecteur est désactivé",
        "La connexion au service externe est désactivée",
        "Le connecteur est arrêté par configuration",
        "La communication distante est volontairement désactivée",
    ]),
]

# Types absents de l'apprentissage, destinés au réglage du rejet.
UNKNOWN = [
    ("payment_failure", "payment", "failure", "Le paiement bancaire a échoué"),
    ("payment_success", "payment", "success", "Le paiement bancaire a été accepté"),
    ("archive_pending", "archive", "pending", "L'archivage du dossier attend son démarrage"),
    ("archive_failure", "archive", "failure", "La création de l'archive a échoué"),
    ("dns_failure", "network", "failure", "La résolution DNS du serveur est impossible"),
    ("cpu_overload", "resources", "overloaded", "Le processeur reste saturé"),
    ("disk_failure", "storage", "failure", "Une erreur matérielle affecte le disque"),
    ("configuration_changed", "configuration", "changed", "La configuration du service a été remplacée"),
]


def save_json(path, value):
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def write_split(split, rows):
    events = []
    answers = []
    start = datetime(2026, 12, 18, tzinfo=timezone.utc)

    for number, (category, topic, result, message, known) in enumerate(
        rows, start=1
    ):
        event = {
            "timestamp": (
                start + timedelta(seconds=number)
            ).isoformat().replace("+00:00", "Z"),
            "level": "INFO",
            "service": "nlp-demo-service",
            "event_type": "application",
            "message": message,
        }
        errors = validate_event(event)
        if errors:
            raise SystemExit(f"Événement invalide : {errors}")
        events.append(event)
        answers.append({
            "source_line": number,
            "category": category,
            "topic": topic,
            "result": result,
            "known_type": known,
        })

    for suffix, values in (("", events), ("-truth", answers)):
        (BASE / f"{split}{suffix}.jsonl").write_text(
            "".join(
                json.dumps(value, ensure_ascii=False) + "\n"
                for value in values
            ),
            encoding="utf-8",
        )
    print(
        f"{split} : {len(rows)} messages, "
        f"{sum(row[4] for row in rows)} connus, "
        f"{sum(not row[4] for row in rows)} inconnus"
    )


def main():
    if BASE.exists():
        raise SystemExit("nlp-v3 existe déjà : aucun remplacement.")

    train = []
    validation = []
    categories = {}

    for category, topic, result, messages in DEFINITIONS:
        categories[category] = {"topic": topic, "result": result}
        train.extend(
            (category, topic, result, message, True)
            for message in messages[:3]
        )
        validation.append((category, topic, result, messages[3], True))

    validation.extend((*row, False) for row in UNKNOWN)

    train_forms = {normalize_message(row[3]) for row in train}
    validation_forms = {normalize_message(row[3]) for row in validation}
    if train_forms & validation_forms:
        raise SystemExit("Formulations partagées entre les deux ensembles.")

    BASE.mkdir(parents=True, exist_ok=False)
    write_split("train", train)
    write_split("validation", validation)

    save_json(BASE / "manifest.json", {
        "version": "nlp-v3-development",
        "categories": categories,
        "files_sha256": {
            path.name: hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(BASE.glob("*.jsonl"))
        },
        "limitations": [
            "Corpus synthétique de développement, encore très petit.",
            "Certaines formulations reprennent des diagnostics antérieurs.",
            "Un test final indépendant reste nécessaire.",
            "Le résultat attendu n'est pas fourni comme champ du message.",
        ],
    })
    print(f"Corpus : {BASE}")


if __name__ == "__main__":
    main()
