"""Préparer les événements et leur contexte pour Logstash."""

import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))

from validation import validate_event  # noqa: E402 - import après préparation de sys.path


def main():
    base = Path.home() / ".local/state/loganalyzer/ml/data"
    output_dir = base / "logstash-input-v1"
    output_dir.mkdir(parents=True, exist_ok=False)

    corpora = (
        ("reference-v1", "train-normal.jsonl",
         "train-manifest.json", "ml-reference-v1"),
        ("validation-v1", "validation.jsonl",
         "validation-manifest.json", "ml-validation-v1"),
    )

    for directory, filename, manifest_name, corpus_id in corpora:
        source = base / directory / filename
        manifest = json.loads(
            (source.parent / manifest_name).read_text(encoding="utf-8")
        )

        digest = hashlib.sha256()
        count = 0
        target = output_dir / filename

        with source.open("rb") as original, target.open(
            "x", encoding="utf-8"
        ) as output:
            for count, line in enumerate(original, start=1):
                digest.update(line)
                event = json.loads(line)
                errors = validate_event(event)
                if errors:
                    raise ValueError(
                        f"{filename}, ligne {count} : {errors}"
                    )

                envelope = {
                    "source": event,
                    "context": {
                        "upload_id": corpus_id,
                        "source_line": count,
                        "original_filename": filename,
                        "source_path": f"/ml-corpus/{filename}",
                    },
                }
                output.write(
                    json.dumps(envelope, ensure_ascii=False) + "\n"
                )

        if (
            count != manifest["events"]
            or digest.hexdigest() != manifest["sha256"]
        ):
            raise ValueError(f"Intégrité incorrecte : {filename}")

        print(f"Préparé : {filename} — {count} événements")

    print(f"Dossier : {output_dir}")


if __name__ == "__main__":
    main()
