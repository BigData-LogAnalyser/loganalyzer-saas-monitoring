"""Prévisualiser l'enrichissement sur des copies de logs ECS."""

from datetime import datetime, timezone
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ml.enrichment import NlpEnricher  # noqa: E402 - import après préparation de sys.path


def main():
    base = Path.home() / ".local/state/loganalyzer/ml"
    source_path = (
        base / "normalization/full-v1/validation-ecs.jsonl"
    )
    if not source_path.is_file():
        raise SystemExit(f"Fichier ECS absent : {source_path}")

    documents = []
    with source_path.open(encoding="utf-8") as source:
        for line in source:
            if line.strip():
                documents.append(json.loads(line))
            if len(documents) == 5:
                break

    if not documents:
        raise SystemExit("Aucun document à analyser.")

    enricher = NlpEnricher(base)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    folder = base / "reports" / f"nlp-enrichment-preview-{stamp}"
    folder.mkdir(parents=True, exist_ok=False)

    with (folder / "enriched.jsonl").open(
        "w", encoding="utf-8"
    ) as output:
        for document in documents:
            enriched = enricher.enrich(document)

            if enriched["message"] != document["message"]:
                raise SystemExit("Message original modifié.")
            if document.get("event") != enriched.get("event"):
                raise SystemExit("Champs event originaux modifiés.")

            output.write(
                json.dumps(enriched, ensure_ascii=False, allow_nan=False)
                + "\n"
            )
            nlp = enriched["loganalyzer"]["nlp"]
            print(f"\nMessage : {enriched['message']}")
            print("Proposition :", nlp["suggested_category"])
            print("Décision :", nlp["decision"])
            print("Confirmation :", nlp["confirmed_category"])
            print("Entités :", nlp["entities"])

    print(f"\nCopies enrichies : {folder / 'enriched.jsonl'}")
    print("Aucune écriture dans Elasticsearch.")
    print("Les fichiers sources restent inchangés.")


if __name__ == "__main__":
    main()
