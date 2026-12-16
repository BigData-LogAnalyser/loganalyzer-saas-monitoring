"""Contrôler les documents ECS produits par le normaliseur Logstash."""

from datetime import datetime
import hashlib
import json
from pathlib import Path


BASE = Path.home() / ".local/state/loganalyzer/ml"
DATASETS = {
    "http": "saas.http",
    "sql": "saas.database",
    "business": "saas.business",
    "application": "saas.application",
}


def date(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def verify(envelope, document):
    source = envelope["source"]
    context = envelope["context"]
    family = source["event_type"]

    expected = {
        "event.id": (
            document["event"]["id"],
            f"{context['upload_id']}:{context['source_line']}",
        ),
        "event.dataset": (
            document["event"]["dataset"], DATASETS[family]
        ),
        "event.kind": (document["event"]["kind"], "event"),
        "ecs.version": (document["ecs"]["version"], "8.17.0"),
        "timestamp": (date(document["@timestamp"]), date(source["timestamp"])),
        "service": (document["service"]["name"], source["service"]),
        "level": (document["log"]["level"], source["level"]),
        "message": (document["message"], source["message"]),
        "upload_id": (
            document["loganalyzer"]["upload_id"], context["upload_id"]
        ),
        "source_line": (
            document["loganalyzer"]["source_line"], context["source_line"]
        ),
        "filename": (
            document["loganalyzer"]["original_filename"],
            context["original_filename"],
        ),
        "source_path": (
            document["log"]["file"]["path"], context["source_path"]
        ),
    }

    for key, (actual, wanted) in expected.items():
        if actual != wanted:
            raise ValueError(f"Champ incorrect : {key}")

    for field in ("source", "context", "tags", "@version"):
        if field in document:
            raise ValueError(f"Champ technique inattendu : {field}")

    for raw, target in (
        ("user_id", "user"),
        ("organization_id", "organization"),
    ):
        if raw in source and document[target]["id"] != source[raw]:
            raise ValueError(f"Identifiant incorrect : {raw}")

    if family == "http":
        if (
            document["url"]["path"] != source["endpoint"]
            or document["http"]["request"]["method"] != source["http_method"]
            or document["http"]["response"]["status_code"]
            != source["status_code"]
            or document["event"]["duration"]
            != source["response_time_ms"] * 1_000_000
        ):
            raise ValueError("Champs HTTP incorrects.")
        if "request_id" in source:
            if document["http"]["request"]["id"] != source["request_id"]:
                raise ValueError("Identifiant HTTP incorrect.")

    elif family == "sql":
        if (
            document["saas"]["database"]["query_name"] != source["db_query"]
            or document["event"]["duration"]
            != source["sql_duration_ms"] * 1_000_000
        ):
            raise ValueError("Champs SQL incorrects.")

    elif family == "business":
        if (
            document["event"]["action"] != source["action"]
            or document["saas"]["feature"] != source["feature"]
        ):
            raise ValueError("Champs métier incorrects.")


def main():
    folder = BASE / "normalization/full-v1"
    reports = []

    for corpus, expected_count in (
        ("train-normal", 112969),
        ("validation", 57529),
    ):
        input_path = BASE / "data/logstash-input-v1" / f"{corpus}.jsonl"
        target = folder / f"{corpus}-ecs.jsonl"
        partial = folder / f"{corpus}-ecs.partial"
        digest = hashlib.sha256()
        count = 0
        technical = 0

        if target.exists():
            raise FileExistsError(f"Fichier déjà validé : {target}")

        with (
            input_path.open(encoding="utf-8") as inputs,
            (folder / f"{corpus}-output.log").open(
                encoding="utf-8"
            ) as results,
            partial.open("xb") as output,
        ):
            for line in results:
                if not line.strip():
                    continue
                try:
                    document = json.loads(line)
                except json.JSONDecodeError:
                    technical += 1
                    continue

                if not isinstance(document, dict):
                    raise ValueError("Document JSON incorrect.")

                original = next(inputs, None)
                if original is None:
                    raise ValueError("Plus de documents que d'entrées.")

                count += 1
                try:
                    verify(json.loads(original), document)
                except (KeyError, TypeError, ValueError) as error:
                    raise ValueError(
                        f"{corpus}, document {count} : {error}"
                    ) from error

                encoded = (
                    json.dumps(document, ensure_ascii=False) + "\n"
                ).encode("utf-8")
                output.write(encoded)
                digest.update(encoded)

            if next(inputs, None) is not None or count != expected_count:
                raise ValueError(f"Nombre de documents incorrect : {corpus}")

        partial.rename(target)
        reports.append({
            "corpus": corpus,
            "documents": count,
            "technical_lines": technical,
            "file": target.name,
            "sha256": digest.hexdigest(),
            "bytes": target.stat().st_size,
        })
        print(f"OK — {corpus} : {count} documents ECS contrôlés")

    (folder / "normalization-report.json").write_text(
        json.dumps(reports, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print("Rapport : normalization-report.json")


if __name__ == "__main__":
    main()
