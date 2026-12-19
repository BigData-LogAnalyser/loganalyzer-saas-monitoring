"""Contrôler le corpus de test des lenteurs et préparer Logstash."""

from collections import Counter
from datetime import datetime
import hashlib
from itertools import zip_longest
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, str(ROOT / "generator"))

from validation import validate_event  # noqa: E402 - import après préparation de sys.path
from generate_ml import normal_events  # noqa: E402 - import après préparation de sys.path


def date(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def main():
    base = Path.home() / ".local/state/loganalyzer/ml"
    folder = base / "data/test-latency-v1"
    manifest = json.loads(
        (folder / "test-latency-manifest.json").read_text(encoding="utf-8")
    )
    plan = json.loads(
        (folder / "test-latency-truth.json").read_text(encoding="utf-8")
    )
    original_plan = (
        ROOT / "generator/ml/test-latency-plan.json"
    ).read_bytes()

    if (
        hashlib.sha256(original_plan).hexdigest()
        != manifest["plan_sha256"]
        or json.loads(original_plan) != plan
    ):
        raise RuntimeError("Le plan diffère de celui utilisé à la génération.")

    frozen = (folder / "frozen-alert-policy.json").read_bytes()
    current = (
        ROOT / "elasticsearch/ml/latency-alert-policy.json"
    ).read_bytes()
    if (
        hashlib.sha256(frozen).hexdigest()
        != manifest["alert_policy_sha256"]
        or current != frozen
    ):
        raise RuntimeError("La politique a changé depuis sa fixation.")

    start = date(plan["start_inclusive"])
    end = date(plan["end_exclusive"])
    baseline = normal_events(start, (end - start).days, plan["seed"])

    output_dir = base / "normalization/test-latency-v1"
    output_dir.mkdir(parents=True, exist_ok=False)
    digest = hashlib.sha256()
    modified = Counter()
    count = 0
    partial = output_dir / "input.partial"

    with (
        (folder / "test-latency.jsonl").open("rb") as source,
        partial.open("x", encoding="utf-8") as output,
    ):
        for count, (normal, line) in enumerate(
            zip_longest(baseline, source), start=1
        ):
            if normal is None or line is None:
                raise RuntimeError("Nombre d'événements inattendu.")

            digest.update(line)
            event = json.loads(line)
            expected = dict(normal)

            if expected["event_type"] == "http":
                expected["request_id"] = f"ml-validation-{count:09d}"

            matches = [
                incident for incident in plan["incidents"]
                if incident["service"] == normal["service"]
                and date(incident["start"])
                <= date(normal["timestamp"])
                < date(incident["end"])
            ]
            if len(matches) > 1:
                raise RuntimeError("Incidents superposés.")

            for incident in matches:
                family, field = {
                    "http_latency": ("http", "response_time_ms"),
                    "sql_latency": ("sql", "sql_duration_ms"),
                }[incident["kind"]]
                if normal["event_type"] == family:
                    expected[field] += incident["added_ms"]
                    modified[incident["id"]] += 1

            if event != expected or validate_event(event):
                raise RuntimeError(f"Événement incorrect : ligne {count}")

            envelope = {
                "source": event,
                "context": {
                    "upload_id": "ml-test-latency-v1",
                    "source_line": count,
                    "original_filename": "test-latency.jsonl",
                    "source_path": "/ml-corpus/test-latency.jsonl",
                },
            }
            output.write(json.dumps(envelope, ensure_ascii=False) + "\n")

    if (
        count != manifest["events"]
        or digest.hexdigest() != manifest["sha256"]
    ):
        raise RuntimeError("Intégrité du corpus incorrecte.")

    for incident in plan["incidents"]:
        number = modified[incident["id"]]
        if number == 0:
            raise RuntimeError(f"Incident sans événement : {incident['id']}")
        print(
            f"OK — {incident['id']} : {number} événements, "
            f"+{incident['added_ms']} ms"
        )

    partial.rename(output_dir / "input.jsonl")
    (output_dir / "corpus-check.json").write_text(
        json.dumps({
            "events": count,
            "source_sha256": digest.hexdigest(),
            "modified_events": dict(modified),
            "frozen_policy_verified": True,
        }, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"Corpus contrôlé : {count} événements.")


if __name__ == "__main__":
    main()
