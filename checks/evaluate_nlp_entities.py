"""Évaluer l'extraction des entités sur le corpus NLP de validation."""

from collections import Counter
from datetime import datetime, timezone
import hashlib
from itertools import zip_longest
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ml.entities import extract_entities  # noqa: E402 - import après préparation de sys.path


BASE = Path.home() / ".local/state/loganalyzer/ml"
DATA = BASE / "data/nlp-v1"


def main():
    manifest = json.loads(
        (DATA / "manifest.json").read_text(encoding="utf-8")
    )
    split = next(
        row for row in manifest["splits"] if row["split"] == "validation"
    )
    event_path = DATA / split["events_file"]
    truth_path = DATA / split["truth_file"]

    for path, expected_hash in (
        (event_path, split["events_sha256"]),
        (truth_path, split["truth_sha256"]),
    ):
        if hashlib.sha256(path.read_bytes()).hexdigest() != expected_hash:
            raise RuntimeError(f"Empreinte incorrecte : {path.name}")

    counts = {
        name: Counter() for name in ("ips", "emails", "usernames", "urls")
    }
    mistakes = []
    exact_messages = 0
    total = 0

    with (
        event_path.open(encoding="utf-8") as events,
        truth_path.open(encoding="utf-8") as truths,
    ):
        for total, pair in enumerate(zip_longest(events, truths), start=1):
            event_line, truth_line = pair
            if event_line is None or truth_line is None:
                raise RuntimeError("Événements et références non alignés.")

            event = json.loads(event_line)
            truth = json.loads(truth_line)
            if truth["source_line"] != total:
                raise RuntimeError("Numéro de ligne de référence incorrect.")

            actual = extract_entities(event["message"])
            expected = truth["expected_entities"]
            exact = True

            for name, counter in counts.items():
                found = set(actual[name])
                wanted = set(expected[name])
                counter["correct"] += len(found & wanted)
                counter["missed"] += len(wanted - found)
                counter["extra"] += len(found - wanted)
                if found != wanted:
                    exact = False

            if exact:
                exact_messages += 1
            else:
                mistakes.append({
                    "source_line": total,
                    "message": event["message"],
                    "expected": expected,
                    "actual": actual,
                })

    if total != split["events"]:
        raise RuntimeError("Nombre de messages incorrect.")

    metrics = {}
    for name, counter in counts.items():
        correct = counter["correct"]
        predicted = correct + counter["extra"]
        expected = correct + counter["missed"]
        precision = correct / predicted if predicted else None
        recall = correct / expected if expected else None
        metrics[name] = {
            "correct": correct,
            "missed": counter["missed"],
            "extra": counter["extra"],
            "precision": precision,
            "recall": recall,
        }
        print(
            f"{name} : {correct} correctes, "
            f"{counter['missed']} manquées, "
            f"{counter['extra']} ajoutées à tort"
        )

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    folder = BASE / "reports" / f"nlp-entities-validation-{stamp}"
    folder.mkdir(parents=True, exist_ok=False)
    report = {
        "split": "validation",
        "messages": total,
        "messages_exactly_extracted": exact_messages,
        "entities": metrics,
        "extractor_sha256": hashlib.sha256(
            (ROOT / "ml/entities.py").read_bytes()
        ).hexdigest(),
        "events_sha256": split["events_sha256"],
        "truth_sha256": split["truth_sha256"],
    }
    for filename, value in (
        ("metrics.json", report),
        ("mistakes.json", mistakes),
    ):
        (folder / filename).write_text(
            json.dumps(value, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    print(f"\nMessages entièrement corrects : {exact_messages}/{total}")
    print(f"Rapports enregistrés : {folder}")


if __name__ == "__main__":
    main()
