"""Indexer une démonstration NLP exclusivement dans le laboratoire."""

from copy import deepcopy
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
from urllib.error import HTTPError
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "checks"))

from ml.enrichment import NlpEnricher  # noqa: E402 - import après préparation de sys.path
from setup_ml import call  # noqa: E402 - import après préparation de sys.path


BASE = Path.home() / ".local/state/loganalyzer/ml"
INDEX = "loganalyzer-logs-2099.01.01"


def main():
    if call("/").get("cluster_name") != "loganalyzer-ml":
        raise SystemExit("Cluster différent du laboratoire : arrêt.")

    try:
        call(f"/{INDEX}")
    except HTTPError as error:
        if error.code != 404:
            raise
    else:
        raise SystemExit(
            "Index de démonstration déjà présent : aucun remplacement."
        )

    template = json.loads(
        (ROOT / "elasticsearch/templates/loganalyzer-logs.json")
        .read_text(encoding="utf-8")
    )
    mapping_path = ROOT / "elasticsearch/ml/nlp-mapping.json"
    if not mapping_path.is_file():
        raise SystemExit("Fragment de mapping NLP absent.")

    fragment = json.loads(mapping_path.read_text(encoding="utf-8"))
    mappings = deepcopy(template["template"]["mappings"])
    mappings["properties"]["loganalyzer"]["properties"]["nlp"] = (
        fragment["properties"]["loganalyzer"]["properties"]["nlp"]
    )

    # Champs ECS utiles aux exemples structurés de démonstration.
    event_fields = mappings["properties"]["event"]["properties"]
    event_fields["category"] = {"type": "keyword"}
    event_fields["outcome"] = {"type": "keyword"}
    mappings.setdefault("_meta", {})["purpose"] = "scrum39-nlp-demo"

    source_path = BASE / "normalization/full-v1/validation-ecs.jsonl"
    copies = []
    with source_path.open(encoding="utf-8") as source:
        for line in source:
            if line.strip():
                copies.append(json.loads(line))
            if len(copies) == 3:
                break

    fixtures = [
        (
            "Connexion autorisée pour utilisateur=demo_user depuis 192.0.2.25",
            {"category": ["authentication"], "outcome": "success"},
        ),
        (
            "Connexion refusée pour utilisateur=test_user depuis 2001:db8::25",
            {"category": ["authentication"], "outcome": "failure"},
        ),
        (
            "La notification destinée à demo@example.org n'a pas pu être envoyée "
            "via https://api.example.org/notifications",
            {},
        ),
        (
            "Connexion refusée",
            {"category": ["authentication"], "outcome": "success"},
        ),
    ]

    for number, (message, extra_event) in enumerate(fixtures, start=1):
        copies.append({
            "@timestamp": "2026-12-18T20:00:00.000Z",
            "ecs": {"version": "8.17.0"},
            "log": {
                "level": "INFO",
                "file": {"path": "synthetic/nlp-demo.jsonl"},
            },
            "service": {"name": "nlp-demo-service"},
            "message": message,
            "event": {
                "dataset": "saas.application",
                "kind": "event",
                "id": f"scrum39-nlp-demo:{number}",
                **extra_event,
            },
            "loganalyzer": {
                "upload_id": "39000000-0000-4000-8000-000000000001",
                "source_line": number,
                "original_filename": "nlp-demo.jsonl",
                "schema_version": "1.0",
            },
        })

    enricher = NlpEnricher(BASE)
    enriched = [enricher.enrich(document) for document in copies]

    # Documents déjà normalisés. Le pipeline d'ingestion est désactivé
    # uniquement sur cet index de démonstration afin de préserver les copies.
    created = call(f"/{INDEX}", {
        "settings": {
            "number_of_shards": 1,
            "number_of_replicas": 0,
            "index.default_pipeline": "_none",
            "index.final_pipeline": "_none",
        },
        "mappings": mappings,
    }, "PUT")
    if not created.get("acknowledged"):
        raise SystemExit("Création de l'index non confirmée.")

    results = []
    for number, document in enumerate(enriched, start=1):
        identifier = f"nlp-demo-{number}"
        encoded_id = quote(identifier, safe="")
        response = call(
            f"/{INDEX}/_create/{encoded_id}?refresh=wait_for",
            document,
            "PUT",
        )
        if response.get("result") != "created":
            raise SystemExit(f"Création non confirmée : {identifier}")

        stored = call(f"/{INDEX}/_doc/{encoded_id}")["_source"]
        if stored != document:
            raise SystemExit("Document enregistré différent du document préparé.")

        decision = stored["loganalyzer"]["nlp"]["decision"]
        results.append({
            "id": identifier,
            "index": INDEX,
            "decision": decision,
        })
        print(f"Enregistré : {identifier} — {decision}")

    count = call(f"/{INDEX}/_count")["count"]
    if count != len(enriched):
        raise SystemExit("Nombre de documents inattendu.")

    report = {
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "cluster": "loganalyzer-ml",
        "index": INDEX,
        "count": count,
        "documents": results,
        "purpose": "Démonstration technique, pas évaluation de performance",
        "ingest_pipeline_disabled_on_demo_index": True,
    }
    folder = BASE / "reports"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "nlp-demo-indexing.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    print(f"\nIndex : {INDEX}")
    print(f"Documents enrichis vérifiés : {count}")
    print("Les corpus existants et les fichiers sources sont conservés.")


if __name__ == "__main__":
    main()
