"""Construire une observation de taux HTTP par service et cinq minutes."""

from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path


BASE = Path.home() / ".local/state/loganalyzer/ml"


def milliseconds(value):
    return int(
        datetime.fromisoformat(
            value.replace("Z", "+00:00")
        ).timestamp() * 1000
    )


def main():
    output_dir = BASE / "data/http-rates-v2"
    output_dir.mkdir(parents=True, exist_ok=False)
    reports = []

    for corpus, directory, filename, manifest_name in (
        (
            "train", "reference-v1", "train-normal.jsonl",
            "train-manifest.json",
        ),
        (
            "validation", "validation-v1", "validation.jsonl",
            "validation-manifest.json",
        ),
    ):
        folder = BASE / "data" / directory
        manifest = json.loads(
            (folder / manifest_name).read_text(encoding="utf-8")
        )
        counts = Counter()
        errors = Counter()
        source_digest = hashlib.sha256()
        source_count = 0

        with (folder / filename).open("rb") as source:
            for source_count, line in enumerate(source, start=1):
                source_digest.update(line)
                event = json.loads(line)
                if event["event_type"] != "http":
                    continue

                bucket = (
                    milliseconds(event["timestamp"])
                    // 300_000 * 300_000
                )
                key = (bucket, event["service"])
                counts[key] += 1
                errors[key] += 500 <= event["status_code"] <= 599

        if (
            source_count != manifest["events"]
            or source_digest.hexdigest() != manifest["sha256"]
        ):
            raise RuntimeError(f"Intégrité incorrecte : {filename}")

        target = output_dir / f"{corpus}.jsonl"
        output_digest = hashlib.sha256()
        with target.open("xb") as output:
            for (bucket, service), total in sorted(counts.items()):
                failed = errors[(bucket, service)]
                document = {
                    "@timestamp": datetime.fromtimestamp(
                        bucket / 1000, timezone.utc
                    ).isoformat(timespec="milliseconds").replace(
                        "+00:00", "Z"
                    ),
                    "service": {"name": service},
                    "event": {
                        "id": f"http-rates-v2:{corpus}:{service}:{bucket}"
                    },
                    "source_corpus": corpus,
                    "http_request_count": total,
                    "http_error_count": failed,
                    "http_error_rate": failed / total,
                }
                encoded = (
                    json.dumps(document, ensure_ascii=False) + "\n"
                ).encode("utf-8")
                output.write(encoded)
                output_digest.update(encoded)

        row = {
            "corpus": corpus,
            "file": target.name,
            "observations": len(counts),
            "http_requests": sum(counts.values()),
            "http_errors": sum(errors.values()),
            "source_sha256": source_digest.hexdigest(),
            "sha256": output_digest.hexdigest(),
        }
        reports.append(row)
        print(
            f"{corpus} : {len(counts)} observations, "
            f"{sum(counts.values())} requêtes HTTP, "
            f"{sum(errors.values())} erreurs"
        )

    (output_dir / "manifest.json").write_text(
        json.dumps(reports, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"Observations préparées : {output_dir}")
    print(
        "Les intervalles sans requête ne reçoivent pas de taux : "
        "absence de trafic ne signifie pas 0 % d'erreurs."
    )


if __name__ == "__main__":
    main()
