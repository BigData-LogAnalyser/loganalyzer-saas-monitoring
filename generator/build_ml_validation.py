"""Construire le corpus de validation et ses preuves séparées."""

import argparse
from collections import Counter
from datetime import datetime
import hashlib
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

from validation import validate_event  # noqa: E402 - import après préparation de sys.path
from generate_ml import make_rng, normal_events  # noqa: E402 - import après préparation de sys.path


def parse_date(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def write_json(path, value):
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def bounded_factor(value):
    """Limiter la multiplication des événements à vingt exemplaires."""
    if type(value) is not int or not 1 <= value <= 20:
        raise ValueError("Le facteur de pic doit être un entier entre 1 et 20.")
    return value


def confined_path(value, workspace):
    """Refuser les chemins qui sortent du dossier de travail choisi."""
    root = Path(workspace).resolve(strict=True)
    if not root.is_dir():
        raise ValueError("Le dossier de travail doit être un répertoire.")
    candidate = Path(value)
    resolved = (
        candidate if candidate.is_absolute() else root / candidate
    ).resolve()
    if not resolved.is_relative_to(root) or resolved == root:
        raise ValueError("Le chemin doit rester dans le dossier de travail.")
    return resolved


def apply_incident(event, incident, rng):
    """Retourner les événements produits après une modification."""
    kind = incident["kind"]

    if kind == "volume_drop":
        if rng.random() >= incident["retained_fraction"]:
            return []

    if kind == "volume_spike":
        return [dict(event) for _ in range(bounded_factor(incident["factor"]))]

    if kind == "http_errors" and event["event_type"] == "http":
        failed = rng.random() < incident["error_probability"]
        event["status_code"] = 503 if failed else 200
        event["level"] = "ERROR" if failed else "INFO"
        event["message"] = (
            "Service temporairement indisponible"
            if failed else "Requête HTTP traitée"
        )

    if kind == "http_latency" and event["event_type"] == "http":
        event["response_time_ms"] += incident["added_ms"]

    if kind == "sql_latency" and event["event_type"] == "sql":
        event["sql_duration_ms"] += incident["added_ms"]

    if kind == "new_message" and event["event_type"] == "application":
        event["message"] = incident["message"]

    return [event]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--workspace", type=Path, default=Path.cwd(),
        help="Dossier contenant le plan et la destination du corpus",
    )
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        args.plan = confined_path(args.plan, args.workspace)
        args.output = confined_path(args.output, args.workspace)
    except (ValueError, OSError, RuntimeError) as error:
        parser.error(str(error))

    plan_bytes = args.plan.read_bytes()
    plan = json.loads(plan_bytes)
    start = parse_date(plan["start_inclusive"])
    end = parse_date(plan["end_exclusive"])
    duration = end - start

    if duration.total_seconds() <= 0 or duration.total_seconds() % 86400:
        parser.error("La période doit contenir des jours complets.")

    incidents = [
        (row, parse_date(row["start"]), parse_date(row["end"]))
        for row in plan["incidents"]
    ]
    allowed = {
        "volume_drop", "volume_spike", "http_errors",
        "http_latency", "sql_latency", "new_message",
    }
    if any(row["kind"] not in allowed for row, _, _ in incidents):
        parser.error("Type d'incident inconnu.")

    # Un dossier neuf protège les résultats précédents.
    args.output.mkdir(parents=True, exist_ok=False)
    rng = make_rng(plan["seed"] + 1000)
    services = Counter()
    families = Counter()
    digest = hashlib.sha256()
    count = 0

    target = args.output / "validation.jsonl"
    with target.open("xb") as output:
        for original in normal_events(start, duration.days, plan["seed"]):
            event = dict(original)
            date = parse_date(event["timestamp"])
            matching = [
                row for row, lower, upper in incidents
                if row["service"] == event["service"]
                and lower <= date < upper
            ]
            if len(matching) > 1:
                raise ValueError("Incidents superposés sur un événement.")

            events = (
                apply_incident(event, matching[0], rng)
                if matching else [event]
            )

            for result in events:
                count += 1
                if result["event_type"] == "http":
                    result["request_id"] = f"ml-validation-{count:09d}"

                errors = validate_event(result)
                if errors:
                    raise ValueError(f"Événement {count} : {errors}")

                line = (
                    json.dumps(result, ensure_ascii=False) + "\n"
                ).encode("utf-8")
                output.write(line)
                digest.update(line)
                services[result["service"]] += 1
                families[result["event_type"]] += 1

    # Ce fichier décrit les incidents, sans ajouter de labels aux logs.
    write_json(args.output / "validation-truth.json", plan)
    manifest = {
        "purpose": "validation",
        "start_inclusive": plan["start_inclusive"],
        "end_exclusive": plan["end_exclusive"],
        "seed": plan["seed"],
        "events": count,
        "services": dict(services),
        "families": dict(families),
        "file": target.name,
        "bytes": target.stat().st_size,
        "sha256": digest.hexdigest(),
        "plan_sha256": hashlib.sha256(plan_bytes).hexdigest(),
        "source_sha256": {
            name: hashlib.sha256(
                Path(__file__).with_name(name).read_bytes()
            ).hexdigest()
            for name in ("generate_ml.py", "build_ml_validation.py")
        },
    }
    write_json(args.output / "validation-manifest.json", manifest)

    print(f"Fichier : {target}")
    print(f"Événements valides : {count}")
    print(f"Taille : {target.stat().st_size / 1024 / 1024:.2f} Mio")
    print("Services :", dict(services))
    print("Familles :", dict(families))
    print("Incidents prévus :", len(incidents))
    print("SHA-256 :", digest.hexdigest())


if __name__ == "__main__":
    main()
