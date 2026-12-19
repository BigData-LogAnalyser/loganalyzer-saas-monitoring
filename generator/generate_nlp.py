"""Générer un corpus textuel synthétique avec références séparées."""

from collections import Counter
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import random
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))

from validation import validate_event  # noqa: E402 - import après préparation de sys.path


KNOWN = {
    "auth_success": [
        "Connexion acceptée pour utilisateur={user} depuis {ip}",
        "Session ouverte pour user={user} depuis adresse {ip}",
        "Authentification réussie depuis {ip} pour username={user}",
    ],
    "auth_failure": [
        "Connexion refusée pour utilisateur={user} depuis {ip}",
        "Échec d'authentification pour user={user}, adresse {ip}",
        "Accès refusé depuis {ip} pour username={user}",
    ],
    "notification_failure": [
        "Échec de notification à {email} via {url}",
        "Envoi du message impossible vers {email}, destination {url}",
        "Notification non distribuée via {url} au destinataire {email}",
    ],
    "sql_slow": [
        "Requête SQL list_tasks lente : durée {duration} ms",
        "Durée excessive de {duration} ms pour la requête SQL list_tasks",
        "La lecture SQL list_tasks a nécessité {duration} ms",
    ],
    "report_ready": [
        "Rapport disponible pour utilisateur={user} sur {url}",
        "Génération du rapport terminée pour user={user}, lien {url}",
        "Le rapport de username={user} peut être consulté via {url}",
    ],
    "connector_retry": [
        "Nouvelle tentative de connexion au connecteur {url}",
        "Connexion au service externe {url} à réessayer",
        "Le connecteur distant {url} nécessite une nouvelle tentative",
    ],
}

VALIDATION_NOVEL = {
    "disk_full": [
        "Écriture impossible : espace disque épuisé",
        "Stockage saturé, aucun espace disponible pour écrire",
    ],
    "queue_backlog": [
        "File de messages saturée : traitements en attente",
        "Accumulation inhabituelle de messages dans la file",
    ],
}

TEST_NOVEL = {
    "certificate_expired": [
        "Certificat TLS expiré pour {url}",
        "Connexion sécurisée bloquée par expiration du certificat de {url}",
    ],
    "quota_exceeded": [
        "Quota de stockage dépassé pour utilisateur={user}",
        "Limite de stockage atteinte par user={user}",
    ],
}

ENTITY_FIELDS = {
    "ip": "ips",
    "email": "emails",
    "user": "usernames",
    "url": "urls",
}


def write_line(output, value):
    encoded = (
        json.dumps(value, ensure_ascii=False, sort_keys=True) + "\n"
    ).encode("utf-8")
    output.write(encoded)


def main():
    output_dir = (
        Path.home() / ".local/state/loganalyzer/ml/data/nlp-v1"
    )
    output_dir.mkdir(parents=True, exist_ok=False)
    manifests = []

    for split_number, (split, day_offset, repetitions, novel) in enumerate((
        ("train", 0, 30, {}),
        ("validation", 14, 10, VALIDATION_NOVEL),
        ("test", 21, 10, TEST_NOVEL),
    )):
        rng = random.Random(3900 + split_number)
        rows = []

        for category, templates in {**KNOWN, **novel}.items():
            known = category in KNOWN
            # La troisième formulation connue est réservée au test.
            chosen = templates if split == "test" else templates[:2]
            for variant, template in enumerate(chosen):
                for _ in range(repetitions):
                    rows.append((category, known, variant, template))
        rng.shuffle(rows)

        counts = Counter()
        event_path = output_dir / f"{split}.jsonl"
        truth_path = output_dir / f"{split}-truth.jsonl"

        with event_path.open("xb") as events, truth_path.open("xb") as truths:
            for index, (category, known, variant, template) in enumerate(
                rows, start=1
            ):
                ipv4_prefix = (
                    "192.0.2", "198.51.100", "203.0.113"
                )[split_number]
                ip = (
                    f"{ipv4_prefix}.{(index - 1) % 200 + 1}"
                    if index % 2 else
                    f"2001:db8:{split_number + 1}::{index:x}"
                )
                values = {
                    "ip": ip,
                    "user": f"{split}_user_{index:04d}",
                    "email": f"{split}.person{index}@example.org",
                    "url": f"https://api.example.org/{split}/items/{index}",
                    "duration": rng.randint(1100, 4500),
                }
                moment = datetime(
                    2026, 11, 1, tzinfo=timezone.utc
                ) + timedelta(days=day_offset, seconds=index)

                event = {
                    "timestamp": moment.isoformat(
                        timespec="milliseconds"
                    ).replace("+00:00", "Z"),
                    "level": "INFO",
                    "service": "nlp-demo-service",
                    "message": template.format(**values),
                    "event_type": "application",
                }
                errors = validate_event(event)
                if errors:
                    raise ValueError(f"{split}, ligne {index} : {errors}")

                expected_entities = {
                    "ips": [], "emails": [], "usernames": [], "urls": [],
                }
                for placeholder, field in ENTITY_FIELDS.items():
                    if "{" + placeholder + "}" in template:
                        expected_entities[field] = [values[placeholder]]

                truth = {
                    "source_line": index,
                    "category": category,
                    "template_id": f"{category}-v{variant + 1}",
                    "known_type": known,
                    "wording_seen_in_training": known and variant < 2,
                    "expected_entities": expected_entities,
                }
                write_line(events, event)
                write_line(truths, truth)
                counts["known" if known else "novel"] += 1

        manifests.append({
            "split": split,
            "events": len(rows),
            "known": counts["known"],
            "novel": counts["novel"],
            "events_file": event_path.name,
            "truth_file": truth_path.name,
            "events_sha256": hashlib.sha256(event_path.read_bytes()).hexdigest(),
            "truth_sha256": hashlib.sha256(truth_path.read_bytes()).hexdigest(),
        })
        print(
            f"{split} : {len(rows)} événements valides, "
            f"{counts['known']} connus, {counts['novel']} nouveaux"
        )

    (output_dir / "manifest.json").write_text(
        json.dumps({
            "version": "nlp-v1",
            "generator_sha256": hashlib.sha256(
                Path(__file__).read_bytes()
            ).hexdigest(),
            "splits": manifests,
        }, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"Corpus NLP : {output_dir}")


if __name__ == "__main__":
    main()
