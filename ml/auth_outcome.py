"""Identifier des résultats explicites d'authentification.

Règles limitées aux formulations couvertes.
Une absence de décision ne signifie pas un nouveau type de message.
"""

import re
import unicodedata


def normalize(text):
    if not isinstance(text, str):
        raise TypeError("Un message texte est attendu.")
    text = unicodedata.normalize("NFKD", text.casefold())
    text = "".join(
        char for char in text if not unicodedata.combining(char)
    )
    return " ".join(text.replace("’", "'").split())


CONTEXT = re.compile(
    r"\b(?:connexion|authentification|session|acces|identifiants)\b"
)

# Ces constructions demandent une analyse plus fine.
AMBIGUOUS = (
    r"\b(?:si|peut-etre|pourrait|devrait|semble)\b",
    r"\b(?:aucun|aucune|sans)\b",
    r"\b(?:non|pas|jamais)\s+(?:refusee?|rejete[e]?|interdite?)\b",
    r"\b(?:pas|jamais)\s+(?:echoue|echouee)\b",
)

FAILURE = (
    r"\b(?:connexion|authentification)\s+"
    r"(?:non\s+|pas\s+)(?:autorisee|acceptee|validee)\b",
    r"\bacces\s+(?:non\s+autorise|refuse|interdit)\b",
    r"\b(?:connexion|authentification)\s+"
    r"(?:refusee|rejetee|interdite|echouee)\b",
    r"\bechec\s+(?:de\s+l'|d'|de\s+)?authentification\b",
    r"\bidentifiants\s+(?:incorrects|invalides)\b",
    r"\bne\s+parvient\s+pas\s+a\s+ouvrir\s+"
    r"(?:sa|la|une)\s+session\b",
)

SUCCESS = (
    r"\b(?:connexion|authentification)\s+"
    r"(?:autorisee|acceptee|validee|reussie)\b",
    r"\bsession\s+ouverte\b",
    r"\bacces\s+autorise\b",
    r"\ba\s+reussi\s+a\s+se\s+connecter\b",
)


def detect_auth_outcome(message):
    """Retourner le résultat et les éléments justifiant la décision."""
    text = normalize(message)
    base = {"topic": None, "outcome": "unknown", "evidence": []}

    if not CONTEXT.search(text):
        return {**base, "reason": "auth_context_not_found"}

    base["topic"] = "authentication"

    if any(re.search(pattern, text) for pattern in AMBIGUOUS):
        return {**base, "reason": "ambiguous_or_unsupported_expression"}

    # Extraire d'abord les échecs, puis masquer ces passages.
    # Cela évite de lire "autorisee" dans "non autorisee" comme un succès.
    failures = []
    remaining = text
    for pattern in FAILURE:
        failures.extend(
            match.group(0) for match in re.finditer(pattern, remaining)
        )
        remaining = re.sub(pattern, " ", remaining)

    successes = []
    for pattern in SUCCESS:
        successes.extend(
            match.group(0) for match in re.finditer(pattern, remaining)
        )

    # Les négations restantes ne sont pas interprétées automatiquement.
    if re.search(r"\b(?:non|pas|jamais)\b", remaining):
        return {
            **base,
            "reason": "unsupported_negation",
            "evidence": failures + successes,
        }

    if successes and failures:
        return {
            **base,
            "reason": "conflicting_outcomes",
            "evidence": failures + successes,
        }
    if failures:
        return {
            **base,
            "outcome": "failure",
            "reason": "explicit_failure",
            "evidence": failures,
        }
    if successes:
        return {
            **base,
            "outcome": "success",
            "reason": "explicit_success",
            "evidence": successes,
        }
    return {**base, "reason": "no_supported_outcome"}
