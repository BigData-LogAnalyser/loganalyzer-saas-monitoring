"""Enrichissement NLP de documents ECS, hors des requêtes Flask."""

from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path

import joblib
import numpy as np
from scipy.sparse import csr_matrix, hstack
from sentence_transformers import SentenceTransformer

from ml.source_document import without_search_fields
from ml.entities import extract_entities
from ml.recurrence import group_document
from ml.log_decision import analyze_log
from ml.text import normalize_message


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def canonical(value):
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True,
        separators=(",", ":"), allow_nan=False,
    ).encode("utf-8")


def classifier_margin(model, features):
    scores = np.sort(model.predict_proba(features), axis=1)
    return scores[:, -1] - scores[:, -2]


class NlpEnricher:
    """Charger les modèles une fois, puis enrichir plusieurs documents."""

    def __init__(self, base):
        self.base = Path(base)
        root = Path(__file__).resolve().parents[1]
        model_path = self.base / "models/nlp-balanced-v1/classifier.joblib"
        corpus = self.base / "data/nlp-balanced-v1"
        encoder_path = self.base / "models/semantic-encoder-check"

        frozen_path = (
            self.base / "reports/nlp-balanced-final-v1/frozen-policy.json"
        )
        frozen = json.loads(frozen_path.read_text(encoding="utf-8"))
        self.model_sha256 = sha256(model_path)
        if self.model_sha256 != frozen["classifier_sha256"]:
            raise ValueError("Le classificateur diffère du candidat testé.")

        self.policy = frozen["policy"]
        actual = (
            self.policy["similarity_threshold"],
            self.policy["topic_margin_threshold"],
            self.policy["result_margin_threshold"],
        )
        if actual != (0.70, 0.0, 0.20):
            raise ValueError("Politique différente de celle du test.")

        # Vérifier que les données ayant servi à construire les références
        # sont celles enregistrées lors de l'apprentissage.
        manifest = json.loads(
            (self.base / "models/nlp-balanced-v1/manifest.json")
            .read_text(encoding="utf-8")
        )
        for filename in ("train.jsonl", "train-truth.jsonl"):
            expected = manifest["training_sources_sha256"][
                f"nlp-balanced-v1/{filename}"
            ]
            if sha256(corpus / filename) != expected:
                raise ValueError(f"Corpus modifié : {filename}")

        if sha256(root / "ml/text.py") != manifest["normalization_sha256"]:
            raise ValueError("Normalisation modifiée depuis l'apprentissage.")

        def read_rows(path):
            with path.open(encoding="utf-8") as source:
                return [
                    json.loads(line) for line in source if line.strip()
                ]

        train = read_rows(corpus / "train.jsonl")
        truth = read_rows(corpus / "train-truth.jsonl")
        if len(train) != len(truth):
            raise ValueError("Références mal alignées.")

        self.model = joblib.load(model_path)
        self.encoder = SentenceTransformer(str(encoder_path), device="cpu")
        self.reference_vectors = self.encoder.encode(
            [normalize_message(row["message"]) for row in train],
            normalize_embeddings=True,
            convert_to_numpy=True,
        )
        self.reference_categories = np.array([
            row["category"] for row in truth
        ])

        # Identifier l'ensemble réellement utilisé : encodeur, règles,
        # classificateur et politique.
        components = {
            "classifier": self.model_sha256,
            "policy": self.policy,
            "encoder": {
                path.relative_to(encoder_path).as_posix(): sha256(path)
                for path in sorted(encoder_path.rglob("*"))
                if path.is_file()
            },
            "rules": {
                name: sha256(root / "ml" / name)
                for name in (
                    "source_document.py", "text.py", "entities.py", "auth_outcome.py",
                    "log_decision.py", "enrichment.py", "recurrence.py",
                )
            },
        }
        fingerprint = hashlib.sha256(canonical(components)).hexdigest()
        self.policy_id = f"balanced-70-20-{fingerprint[:16]}"

    def enrich(self, document):
        if not isinstance(document, dict):
            raise TypeError("Un document ECS est attendu.")
        message = document.get("message")
        if not isinstance(message, str) or not message.strip():
            raise ValueError("Un message non vide est requis.")

        result = deepcopy(document)
        metadata = result.setdefault("loganalyzer", {})
        if not isinstance(metadata, dict):
            raise ValueError("Métadonnées loganalyzer incorrectes.")

        # Calculer l'empreinte du document sans son ancien enrichissement.
        metadata.pop("nlp", None)
        source_sha256 = hashlib.sha256(
            canonical(without_search_fields(result))
        ).hexdigest()

        text = normalize_message(message)
        vector = self.encoder.encode(
            [text], normalize_embeddings=True, convert_to_numpy=True
        )
        features = hstack([
            csr_matrix(vector),
            self.model["vectorizer"].transform([text]),
        ], format="csr")

        topic_model = self.model["topic_model"]
        topic = str(topic_model.predict(features)[0])
        specialist = self.model["outcome_models"][topic]
        outcome = str(specialist.predict(features)[0])
        category = self.model["category_for_pair"][(topic, outcome)]

        positions = np.flatnonzero(
            self.reference_categories == category
        )
        similarity = float(
            (vector[0] @ self.reference_vectors[positions].T).max()
        )
        topic_margin = float(classifier_margin(topic_model, features)[0])
        result_margin = float(classifier_margin(specialist, features)[0])

        rejection = []
        if similarity < self.policy["similarity_threshold"]:
            rejection.append("low_category_similarity")
        if topic_margin < self.policy["topic_margin_threshold"]:
            rejection.append("small_topic_margin")
        if result_margin < self.policy["result_margin_threshold"]:
            rejection.append("small_result_margin")

        decision = analyze_log(
            result,
            model_category=category,
            rejection_reason=";".join(rejection) if rejection else None,
        )

        metadata["nlp"] = {
            "schema_version": "1.0",
            "model_id": "nlp-balanced-v1",
            "model_sha256": self.model_sha256,
            "policy_id": self.policy_id,
            "source_sha256": source_sha256,
            "analyzed_at": datetime.now(timezone.utc).isoformat(),
            "suggested_topic": topic,
            "suggested_result": outcome,
            "suggested_category": category,
            "confirmed_category": decision["confirmed_category"],
            "decision": decision["decision"],
            "reasons": decision["reasons"],
            "similarity": similarity,
            "topic_margin": topic_margin,
            "result_margin": result_margin,
            "entities": extract_entities(message),
            "group": group_document(result),
            "evidence": {
                "decision_topic": decision["topic"],
                "decision_outcome": decision["outcome"],
                "items": decision["evidence"],
                "model_rejection_reasons": rejection,
            },
        }
        return result
