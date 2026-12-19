"""Construction du corpus synthétique ML de LogAnalyzer."""

from datetime import timezone
import random


SERVICES = ("task-service", "project-service", "report-service")

RESOURCES = {
    "task-service": ("tasks", "list_tasks"),
    "project-service": ("projects", "list_projects"),
    "report-service": ("reports", "report_summary"),
}

BUSINESS_PAIRS = (
    ("task-created", "tasks"),
    ("project-viewed", "projects"),
    ("report-generated", "reports"),
)


def timestamp(date):
    """Produire une date UTC compatible avec le contrat des logs."""
    return date.astimezone(timezone.utc).isoformat(
        timespec="milliseconds"
    ).replace("+00:00", "Z")


def normal_event(index, date, service, rng):
    """Construire un événement normal avec un générateur aléatoire fourni."""
    resource, query = RESOURCES[service]
    family = rng.choices(
        ("http", "sql", "business", "application"),
        weights=(65, 15, 15, 5),
        k=1,
    )[0]

    event = {
        "timestamp": timestamp(date),
        "level": "INFO",
        "service": service,
        "message": "Traitement terminé",
        "event_type": family,
        "user_id": f"U{rng.randint(1, 100):03d}",
        "organization_id": f"ORG{rng.randint(1, 5)}",
    }

    if family == "http":
        failed = rng.random() < 0.02
        event.update({
            "message": (
                "Service temporairement indisponible"
                if failed else "Requête HTTP traitée"
            ),
            "level": "ERROR" if failed else "INFO",
            "endpoint": f"/api/{resource}",
            "http_method": "GET",
            "status_code": 503 if failed else 200,
            "response_time_ms": max(10, round(rng.gauss(150, 30))),
            "request_id": f"ml-request-{index:09d}",
        })

    elif family == "sql":
        event.update({
            "message": "Requête SQL exécutée",
            "db_query": query,
            "sql_duration_ms": max(1, round(rng.gauss(60, 15))),
        })

    elif family == "business":
        position = SERVICES.index(service)
        action, feature = BUSINESS_PAIRS[position]
        event.update({
            "message": f"Action {action} effectuée",
            "action": action,
            "feature": feature,
        })

    else:
        event["message"] = "Traitement applicatif terminé"

    return event


def make_rng(seed):
    """Isoler le hasard pour reproduire les mêmes événements."""
    return random.Random(seed)


def normal_events(start, days, seed=39):
    """Générer une activité habituelle par intervalles de cinq minutes."""
    from datetime import timedelta

    if start.utcoffset() is None:
        raise ValueError("La date de départ doit préciser son fuseau.")
    if days < 1:
        raise ValueError("Le nombre de jours doit être positif.")

    start = start.astimezone(timezone.utc)
    rng = make_rng(seed)
    index = 0

    for bucket in range(days * 24 * 12):
        bucket_start = start + timedelta(minutes=5 * bucket)
        batch = []

        # Journée synthétique exprimée en UTC.
        daytime = 8 <= bucket_start.hour < 18

        for position, service in enumerate(SERVICES):
            # Les trois services n'ont pas exactement le même trafic.
            typical = (12 if daytime else 4) + position * 2
            count = rng.randint(
                max(1, typical - 2),
                typical + 2,
            )

            for _ in range(count):
                index += 1
                date = bucket_start + timedelta(
                    milliseconds=rng.randrange(300_000)
                )
                batch.append(
                    normal_event(index, date, service, rng)
                )

        # Conserver l'ordre chronologique dans le fichier.
        yield from sorted(batch, key=lambda event: event["timestamp"])
