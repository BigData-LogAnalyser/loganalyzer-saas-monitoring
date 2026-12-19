"""Regrouper les messages et mesurer leur proximité avec les groupes."""

import numpy as np
from sklearn.cluster import AgglomerativeClustering
from sklearn.preprocessing import normalize

from ml.text import normalize_message


def fit_groups(vectorizer, messages, distance_threshold=0.30):
    """Construire les groupes uniquement à partir de l'apprentissage."""
    texts = sorted({
        normalize_message(message) for message in messages
    })
    if not texts or any(not text for text in texts):
        raise ValueError("Des messages non vides sont requis.")

    vectors = vectorizer.transform(texts)
    if np.any(vectors.getnnz(axis=1) == 0):
        raise ValueError("Un message ne contient aucun terme reconnu.")

    if len(texts) == 1:
        labels = np.array([0])
    else:
        labels = AgglomerativeClustering(
            n_clusters=None,
            metric="cosine",
            linkage="average",
            distance_threshold=distance_threshold,
        ).fit_predict(vectors.toarray())

    groups = []
    centroids = []

    for label in sorted(set(labels)):
        positions = np.flatnonzero(labels == label)
        centroids.append(
            np.asarray(vectors[positions].mean(axis=0)).ravel()
        )
        groups.append({
            "group_id": len(groups),
            "normalized_templates": [
                texts[position] for position in positions
            ],
        })

    return {
        "vectorizer": vectorizer,
        "centroids": normalize(np.vstack(centroids)),
        "groups": groups,
        "distance_threshold": distance_threshold,
    }


def assign_groups(model, messages, minimum_similarity=0.65):
    """Associer chaque message au groupe le plus proche."""
    if not 0 <= minimum_similarity <= 1:
        raise ValueError("La similarité minimale doit être entre 0 et 1.")
    if not messages:
        return []

    texts = [normalize_message(message) for message in messages]
    vectors = model["vectorizer"].transform(texts)
    similarities = np.asarray(vectors @ model["centroids"].T)

    predictions = []
    for row in similarities:
        nearest = int(np.argmax(row))
        similarity = float(np.clip(row[nearest], 0, 1))
        novel = similarity < minimum_similarity

        predictions.append({
            "group_id": None if novel else nearest,
            "nearest_group_id": nearest,
            "similarity": similarity,
            "potentially_novel": novel,
        })

    return predictions
