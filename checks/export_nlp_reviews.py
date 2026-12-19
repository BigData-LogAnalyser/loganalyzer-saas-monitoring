"""Exporter les vérifications humaines dans une réserve hors apprentissage."""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import subprocess
from urllib.error import HTTPError
from urllib.parse import quote

from setup_ml import call


MONGO_READER = """
import json
import os
from pymongo import MongoClient

if os.environ.get("MONGODB_DATABASE") != "loganalyzer_ml":
    raise SystemExit("Base différente du laboratoire.")

with MongoClient(
    os.environ.get("MONGODB_HOST", "mongodb"),
    int(os.environ.get("MONGODB_PORT", "27017")),
    serverSelectionTimeoutMS=3000,
) as client:
    rows = list(
        client["loganalyzer_ml"]["nlp_reviews"]
        .find({})
        .sort([("reviewed_at", -1), ("_id", -1)])
        .limit(1001)
    )
    if len(rows) > 1000:
        raise SystemExit("Plus de 1000 vérifications : pagination à ajouter.")
    print(json.dumps(rows, ensure_ascii=False))
"""


def main():
    if call("/").get("cluster_name") != "loganalyzer-ml":
        raise RuntimeError("Le laboratoire ML est requis.")

    raw = subprocess.check_output(
        ["docker", "exec", "-i", "loganalyzer-ml-webapp-1", "python", "-c", MONGO_READER],
        text=True,
    )
    reviews = json.loads(raw)
    latest = {}
    for review in reviews:
        key = (review["index"], review["log_id"])
        latest.setdefault(key, review)

    exported = []
    counts = {"verified_candidates": 0, "undetermined": 0, "source_changed_or_missing": 0}

    for (index, identifier), review in latest.items():
        if not re.fullmatch(
            r"loganalyzer-logs-(?:\d{4}\.\d{2}\.\d{2}|ml-[a-z0-9]+(?:-[a-z0-9]+)*)",
            index,
        ):
            raise RuntimeError("Index de vérification inattendu.")

        row = {
            "review": review,
            "training_ready": False,
            "usage": "quarantine_not_for_training",
            "split_assignment": "not_assigned",
        }
        try:
            source = call(f"/{index}/_doc/{quote(identifier, safe='')}")["_source"]
        except HTTPError as error:
            if error.code != 404:
                raise
            source = None

        if source is not None:
            metadata = source.get("loganalyzer", {})
            for field in ("nlp", "search_text", "search_values"):
                metadata.pop(field, None)
            digest = hashlib.sha256(json.dumps(
                source, sort_keys=True, ensure_ascii=False,
                separators=(",", ":"), allow_nan=False,
            ).encode()).hexdigest()
        else:
            digest = None

        if digest != review["source_sha256"]:
            row["status"] = "source_changed_or_missing"
        elif review["category"] == "undetermined":
            row["status"] = "undetermined"
            row["document"] = source
        else:
            row["status"] = "verified_candidates"
            row["document"] = source

        counts[row["status"]] += 1
        exported.append(row)

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    folder = (
        Path.home() / ".local/state/loganalyzer/ml"
        / "review-exports" / stamp
    )
    folder.mkdir(parents=True, exist_ok=False)
    (folder / "review-candidates.jsonl").write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in exported),
        encoding="utf-8",
    )
    (folder / "manifest.json").write_text(json.dumps({
        "created_at": datetime.now(timezone.utc).isoformat(),
        "stored_reviews": len(reviews),
        "latest_reviews_per_document": len(exported),
        "counts": counts,
        "training_ready": False,
        "requirements_before_training": [
            "Vérifier la qualité des annotations.",
            "Identifier les corpus et exclure les exemples de test final.",
            "Affecter les exemples aux bons ensembles sans fuite de données.",
            "Entraîner une nouvelle version séparée et l’évaluer avant remplacement.",
        ],
    }, ensure_ascii=False, indent=2), encoding="utf-8")

    print("Vérifications enregistrées :", len(reviews))
    print("Derniers choix exportés :", len(exported))
    print("Bilan :", json.dumps(counts, ensure_ascii=False))
    print("Export :", folder)
    print("Aucun exemple ajouté à l’apprentissage ; modèle inchangé.")


if __name__ == "__main__":
    main()
