"""Vérifier les incidents du test et préparer l'entrée Logstash."""

from datetime import datetime
import hashlib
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
    folder = base / "data/test-volume-v1"
    plan = json.loads(
        (folder / "test-volume-truth.json").read_text(encoding="utf-8")
    )
    manifest = json.loads(
        (folder / "test-volume-manifest.json").read_text(encoding="utf-8")
    )
    start = date(plan["start_inclusive"])
    end = date(plan["end_exclusive"])
    incidents = plan["incidents"]

    def matches(event, incident):
        return (
            event["service"] == incident["service"]
            and date(incident["start"])
            <= date(event["timestamp"])
            < date(incident["end"])
        )

    before = [0] * len(incidents)
    after = [0] * len(incidents)

    for event in normal_events(start, (end - start).days, plan["seed"]):
        for position, incident in enumerate(incidents):
            if matches(event, incident):
                before[position] += 1

    output_dir = base / "normalization/test-volume-v1"
    output_dir.mkdir(parents=True, exist_ok=False)
    partial = output_dir / "input.partial"
    digest = hashlib.sha256()
    count = 0

    with (
        (folder / "test-volume.jsonl").open("rb") as source,
        partial.open("x", encoding="utf-8") as output,
    ):
        for count, line in enumerate(source, start=1):
            digest.update(line)
            event = json.loads(line)
            errors = validate_event(event)
            if errors or not start <= date(event["timestamp"]) < end:
                raise ValueError(f"Événement incorrect : ligne {count}")

            for position, incident in enumerate(incidents):
                if matches(event, incident):
                    after[position] += 1

            envelope = {
                "source": event,
                "context": {
                    "upload_id": "ml-test-volume-v1",
                    "source_line": count,
                    "original_filename": "test-volume.jsonl",
                    "source_path": "/ml-corpus/test-volume.jsonl",
                },
            }
            output.write(json.dumps(envelope, ensure_ascii=False) + "\n")

    if (
        count != manifest["events"]
        or digest.hexdigest() != manifest["sha256"]
    ):
        raise ValueError("Intégrité du corpus incorrecte.")

    results = []
    for position, incident in enumerate(incidents):
        if incident["kind"] == "volume_spike":
            expected = before[position] * incident["factor"]
        elif (
            incident["kind"] == "volume_drop"
            and incident["retained_fraction"] == 0
        ):
            expected = 0
        else:
            raise ValueError("Type d'incident non pris en charge.")

        valid = before[position] > 0 and after[position] == expected
        results.append({
            "incident": incident["id"],
            "before": before[position],
            "after": after[position],
            "passed": valid,
        })
        print(
            f"{'OK' if valid else 'ÉCHEC'} — {incident['id']} : "
            f"{before[position]} → {after[position]} événements"
        )

    if not all(result["passed"] for result in results):
        raise ValueError("Au moins un incident est incorrect.")

    partial.rename(output_dir / "input.jsonl")
    (output_dir / "corpus-check.json").write_text(
        json.dumps({
            "events": count,
            "source_sha256": digest.hexdigest(),
            "incidents": results,
        }, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"Corpus contrôlé : {count} événements.")
    print(f"Entrée Logstash : {output_dir / 'input.jsonl'}")


if __name__ == "__main__":
    main()
