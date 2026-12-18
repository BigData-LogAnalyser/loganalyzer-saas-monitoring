"""Préparation des messages et représentation numérique TF-IDF."""

from ipaddress import ip_address
import re

from sklearn.feature_extraction.text import TfidfVectorizer

from ml.entities import EMAIL, IP_CANDIDATE, URL, USERNAME


def normalize_message(message):
    """Masquer les valeurs variables en conservant les mots du message."""
    if not isinstance(message, str):
        raise TypeError("Le message doit être une chaîne.")

    text = URL.sub(" entity_url ", message)
    text = EMAIL.sub(" entity_email ", text)
    text = USERNAME.sub(" utilisateur=entity_user ", text)

    def replace_ip(match):
        candidate = match.group().rstrip(".")
        if "." not in candidate and ":" not in candidate:
            return match.group()
        try:
            ip_address(candidate)
        except ValueError:
            return match.group()
        return " entity_ip "

    text = IP_CANDIDATE.sub(replace_ip, text)
    text = re.sub(r"\b\d+\b", " entity_number ", text)
    return " ".join(text.lower().split())


def make_vectorizer():
    """Construire une représentation des mots et paires de mots."""
    return TfidfVectorizer(
        strip_accents="unicode",
        lowercase=True,
        ngram_range=(1, 2),
        sublinear_tf=True,
        norm="l2",
    )
