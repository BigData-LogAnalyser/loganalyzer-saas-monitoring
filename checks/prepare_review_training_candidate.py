"""Préparer un corpus candidat sans modifier les données ni le modèle actuels."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from ml.text import normalize_message  # noqa: E402


BASE = Path.home() / ".local/state/loganalyzer/ml"


def read_rows(path):
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--export", required=True)
    args = parser.parse_args()
    if Path(args.export).name != args.export:
        parser.error("Nom d’export incorrect.")

    original = BASE / "data/nlp-balanced-v1"
    exported = BASE / "review-exports" / args.export / "review-candidates.jsonl"
    final_plan = BASE / "reports/nlp-balanced-final-v1/test-plan.json"

    train = read_rows(original / "train.jsonl")
    truth = read_rows(original / "train-truth.jsonl")
    validation = read_rows(original / "validation.jsonl")
    final_cases = json.loads(final_plan.read_text(encoding="utf-8"))

    if len(train) != len(truth):
        raise RuntimeError("Apprentissage mal aligné.")
    if not isinstance(final_cases, list) or not final_cases:
        raise RuntimeError("Plan de test final inattendu.")

    taxonomy = {}
    existing = {}
    for number, (event, label) in enumerate(zip(train, truth), start=1):
        if label["source_line"] != number:
            raise RuntimeError("Étiquettes d’apprentissage mal alignées.")
        category = label["category"]
        pair = (label["topic"], label["result"])
        if category in taxonomy and taxonomy[category] != pair:
            raise RuntimeError("Taxonomie incohérente.")
        taxonomy[category] = pair
        text = normalize_message(event["message"])
        if text in existing and existing[text] != category:
            raise RuntimeError("Messages identiques avec des catégories différentes.")
        existing[text] = category

    protected = {
        normalize_message(event["message"])
        for event in validation + final_cases
    }
    if set(existing) & protected:
        raise RuntimeError("Chevauchement initial avec la validation ou le test final.")

    decisions = []
    additions = []
    for item in read_rows(exported):
        review = item["review"]
        source = item.get("document") or {}
        category = review["category"]
        message = source.get("message")
        status = "excluded"

        if item["status"] != "verified_candidates":
            reason = "Vérification non exploitable."
        elif category not in taxonomy:
            reason = "Catégorie absente de la taxonomie actuelle."
        elif not isinstance(message, str) or not message.strip():
            reason = "Message absent."
        else:
            text = normalize_message(message)
            if text in protected:
                reason = "Exemple réservé à la validation ou au test final."
            elif text in existing:
                reason = (
                    "Déjà présent dans l’apprentissage."
                    if existing[text] == category
                    else "Conflit avec une étiquette existante."
                )
            elif source.get("event", {}).get("dataset") != "saas.application":
                reason = "Format à examiner avant conversion dans ce corpus."
            else:
                event = {
                    "timestamp": source["@timestamp"],
                    "level": source["log"]["level"],
                    "service": source["service"]["name"],
                    "message": message,
                    "event_type": "application",
                }
                topic, result = taxonomy[category]
                train.append(event)
                truth.append({
                    "source_line": len(train),
                    "category": category,
                    "topic": topic,
                    "result": result,
                    "known_type": True,
                })
                existing[text] = category
                additions.append({
                    "source_line": len(train),
                    "review_id": review["_id"],
                    "index": review["index"],
                    "log_id": review["log_id"],
                    "source_sha256": review["source_sha256"],
                    "category": category,
                })
                status = "included"
                reason = "Correction ajoutée au corpus candidat."

        decisions.append({
            "review_id": review["_id"], "status": status, "reason": reason,
        })

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    destination = BASE / "data" / ("nlp-reviewed-candidate-" + stamp)
    destination.mkdir(parents=True, exist_ok=False)

    for filename, rows in (("train.jsonl", train), ("train-truth.jsonl", truth)):
        (destination / filename).write_text(
            "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows),
            encoding="utf-8",
        )
    for filename in ("validation.jsonl", "validation-truth.jsonl"):
        (destination / filename).write_bytes((original / filename).read_bytes())

    manifest = json.loads(
        (original / "manifest.json").read_text(encoding="utf-8")
    )
    manifest["review_candidate"] = {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "base_corpus": str(original),
        "export": str(exported),
        "training_count": len(train),
        "added_count": len(additions),
        "additions": additions,
        "decisions": decisions,
        "protected_final_plan_sha256": digest(final_plan),
        "files_sha256": {
            filename: digest(destination / filename)
            for filename in (
                "train.jsonl", "train-truth.jsonl",
                "validation.jsonl", "validation-truth.jsonl",
            )
        },
        "status": "candidate_not_trained",
    }
    (destination / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    print("Corrections ajoutées :", len(additions))
    print("Exemples d’apprentissage :", len(train))
    for decision in decisions:
        print(decision["status"], "—", decision["reason"])
    print("Corpus candidat :", destination)
    print("Validation copiée à l’identique ; test final exclu.")
    print("Aucun entraînement et aucun remplacement du modèle.")


if __name__ == "__main__":
    main()
