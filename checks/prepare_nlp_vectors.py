"""Apprendre la représentation textuelle sans utiliser les références."""

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import joblib  # noqa: E402 - import après préparation de sys.path
import sklearn  # noqa: E402 - import après préparation de sys.path

from ml.text import make_vectorizer, normalize_message  # noqa: E402 - import après préparation de sys.path


def main():
    base = Path.home() / ".local/state/loganalyzer/ml"
    data = base / "data/nlp-v1"
    manifest = json.loads(
        (data / "manifest.json").read_text(encoding="utf-8")
    )

    texts = {}
    for split in ("train", "validation"):
        row = next(
            item for item in manifest["splits"] if item["split"] == split
        )
        path = data / row["events_file"]
        if hashlib.sha256(path.read_bytes()).hexdigest() != row["events_sha256"]:
            raise RuntimeError(f"Empreinte incorrecte : {split}")
        texts[split] = [
            normalize_message(json.loads(line)["message"])
            for line in path.read_text(encoding="utf-8").splitlines()
        ]
        if len(texts[split]) != row["events"]:
            raise RuntimeError(f"Nombre de messages incorrect : {split}")

    vectorizer = make_vectorizer()
    train_vectors = vectorizer.fit_transform(texts["train"])
    validation_vectors = vectorizer.transform(texts["validation"])

    folder = base / "models/nlp-tfidf-v1"
    folder.mkdir(parents=True, exist_ok=False)
    joblib.dump(vectorizer, folder / "vectorizer.joblib")

    report = {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "sklearn_version": sklearn.__version__,
        "training_messages": len(texts["train"]),
        "distinct_normalized_training_messages": len(set(texts["train"])),
        "features": train_vectors.shape[1],
        "validation_messages": len(texts["validation"]),
        "validation_zero_vectors": int(
            (validation_vectors.getnnz(axis=1) == 0).sum()
        ),
        "training_events_sha256": next(
            row["events_sha256"] for row in manifest["splits"]
            if row["split"] == "train"
        ),
        "text_code_sha256": hashlib.sha256(
            (ROOT / "ml/text.py").read_bytes()
        ).hexdigest(),
    }
    (folder / "manifest.json").write_text(
        json.dumps(report, indent=2) + "\n",
        encoding="utf-8",
    )

    print(f"Messages d'apprentissage : {len(texts['train'])}")
    print(f"Formes normalisées distinctes : {len(set(texts['train']))}")
    print(f"Caractéristiques numériques : {train_vectors.shape[1]}")
    print(f"Messages de validation transformés : {len(texts['validation'])}")
    print(f"Messages de validation sans mot reconnu : {report['validation_zero_vectors']}")
    print(f"Représentation enregistrée : {folder}")
    print("Aucun fichier de correction ni corpus de test final utilisé.")


if __name__ == "__main__":
    main()
