"""Évaluer le candidat équilibré et la décision hybride en développement."""

import json
from pathlib import Path
import sys

import joblib
import numpy as np
from scipy.sparse import csr_matrix, hstack
from sentence_transformers import SentenceTransformer

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ml.log_decision import analyze_log  # noqa: E402 - import après préparation de sys.path
from ml.text import normalize_message  # noqa: E402 - import après préparation de sys.path


BASE = Path.home() / ".local/state/loganalyzer/ml"
CANDIDATE = (
    BASE / "reports/nlp-v3-diagnostic-20261218T201148459845Z"
    / "balanced-strength-10.joblib"
)
SIMILARITY_THRESHOLD = 0.70
MARGIN_THRESHOLD = 0.02


def read_jsonl(path):
    with path.open(encoding="utf-8") as source:
        return [json.loads(line) for line in source if line.strip()]


def minimum_margin(model, features):
    probabilities = np.sort(model.predict_proba(features), axis=1)
    return probabilities[:, -1] - probabilities[:, -2]


def main():
    corpus = BASE / "data/nlp-v3"
    events = read_jsonl(corpus / "validation.jsonl")
    truth = read_jsonl(corpus / "validation-truth.jsonl")
    if len(events) != len(truth):
        raise SystemExit("Corpus mal aligné.")
    for number, expected in enumerate(truth, start=1):
        if expected["source_line"] != number:
            raise SystemExit("Ordre des réponses incorrect.")

    model = joblib.load(CANDIDATE)
    encoder = SentenceTransformer(
        str(BASE / "models/semantic-encoder-check"), device="cpu"
    )
    texts = [normalize_message(event["message"]) for event in events]
    vectors = encoder.encode(
        texts, normalize_embeddings=True, convert_to_numpy=True
    )
    features = hstack([
        csr_matrix(vectors),
        model["vectorizer"].transform(texts),
    ], format="csr")

    topics = model["topic_model"].predict(features)
    outcomes = model["result_model"].predict(features)
    margins = np.minimum(
        minimum_margin(model["topic_model"], features),
        minimum_margin(model["result_model"], features),
    )
    references = np.load(
        BASE / "models/nlp-v3/reference-vectors.npy",
        allow_pickle=False,
    )
    similarities = (vectors @ references.T).max(axis=1)

    rows = []
    for number, (event, expected) in enumerate(zip(events, truth)):
        proposed = model["category_mapping"].get(
            (topics[number], outcomes[number])
        )
        reasons = []
        if proposed is None:
            reasons.append("unsupported_topic_result_pair")
        if similarities[number] < SIMILARITY_THRESHOLD:
            reasons.append("low_reference_similarity")
        if margins[number] < MARGIN_THRESHOLD:
            reasons.append("small_classification_margin")

        # Les événements de ce corpus sont des messages applicatifs :
        # nous n'inventons pas event.outcome à partir des réponses attendues.
        document = {
            "message": event["message"],
            "event": {"dataset": "saas.application"},
        }
        decision = analyze_log(
            document,
            model_category=proposed,
            rejection_reason=";".join(reasons) if reasons else None,
        )

        rows.append({
            "message": event["message"],
            "expected": expected,
            "proposed_topic": str(topics[number]),
            "proposed_result": str(outcomes[number]),
            "proposed_category": proposed,
            "similarity": float(similarities[number]),
            "margin": float(margins[number]),
            "model_rejected": bool(reasons),
            "decision": decision,
        })

    known = [row for row in rows if row["expected"]["known_type"]]
    unknown = [row for row in rows if not row["expected"]["known_type"]]

    correct_proposals = sum(
        not row["model_rejected"]
        and row["proposed_category"] == row["expected"]["category"]
        for row in known
    )
    wrong_proposals = sum(
        not row["model_rejected"]
        and row["proposed_category"] != row["expected"]["category"]
        for row in known
    )
    rejected_known = sum(row["model_rejected"] for row in known)
    accepted_unknown = sum(not row["model_rejected"] for row in unknown)

    confirmed = [
        row for row in rows
        if row["decision"]["confirmed_category"] is not None
    ]
    wrong_confirmations = [
        row for row in confirmed
        if (
            not row["expected"]["known_type"]
            or row["decision"]["confirmed_category"]
            != row["expected"]["category"]
        )
    ]

    metrics = {
        "similarity_threshold": SIMILARITY_THRESHOLD,
        "margin_threshold": MARGIN_THRESHOLD,
        "known_total": len(known),
        "known_correct_accepted_proposals": int(correct_proposals),
        "known_wrong_accepted_proposals": int(wrong_proposals),
        "known_rejected": int(rejected_known),
        "unknown_total": len(unknown),
        "unknown_accepted_proposals": int(accepted_unknown),
        "confirmed_categories": len(confirmed),
        "wrong_confirmations": len(wrong_confirmations),
        "scope": "Validation de développement, pas test final indépendant",
    }

    print("\nPropositions ML après filtrage :")
    print(f"Connus corrects acceptés : {correct_proposals}/{len(known)}")
    print(f"Connus incorrects acceptés : {wrong_proposals}")
    print(f"Connus rejetés : {rejected_known}")
    print(f"Inconnus acceptés : {accepted_unknown}/{len(unknown)}")

    print("\nDécision hybride :")
    print(f"Catégories confirmées par preuve explicite : {len(confirmed)}")
    print(f"Confirmations incorrectes : {len(wrong_confirmations)}")
    print("Les autres propositions ne sont pas des tags confirmés.")

    print("\nInconnus encore acceptés par le filtre ML :")
    for row in unknown:
        if not row["model_rejected"]:
            print(
                f"{row['message']} → {row['proposed_category']} "
                f"({row['decision']['decision']})"
            )

    proof = ROOT / "docs/ml/preuves/nlp"
    for filename, value in (
        ("v3-balanced-hybrid-metrics.json", metrics),
        ("v3-balanced-hybrid-predictions.json", rows),
    ):
        (proof / filename).write_text(
            json.dumps(value, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    print("\nComparaison enregistrée. Aucun modèle modifié, aucun tag indexé.")


if __name__ == "__main__":
    main()
