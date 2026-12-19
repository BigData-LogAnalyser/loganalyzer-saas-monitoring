"""Extraction par règles d'entités techniques dans les messages."""

from ipaddress import ip_address
import re
from urllib.parse import urlsplit


EMAIL = re.compile(
    r"(?<![\w.+-])"
    r"[A-Za-z0-9._%+-]+@"
    r"(?:[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?\.)+"
    r"[A-Za-z]{2,63}(?![\w-])"
)
URL = re.compile(r"""https?://[^\s<>"']+""", re.IGNORECASE)
USERNAME = re.compile(
    r"\b(?:utilisateur|user|username)\s*[=:]\s*"
    r"([A-Za-z0-9][A-Za-z0-9_.-]{0,63})(?![\w.-])",
    re.IGNORECASE,
)
IP_CANDIDATE = re.compile(r"(?<![\w])[\da-fA-F:.]+(?![\w])")


def extract_entities(message):
    """Retourner les entités distinctes, triées par type."""
    if not isinstance(message, str):
        raise TypeError("Le message doit être une chaîne.")

    ips = set()
    for match in IP_CANDIDATE.finditer(message):
        candidate = match.group().rstrip(".")
        if "." not in candidate and ":" not in candidate:
            continue
        try:
            ips.add(str(ip_address(candidate)))
        except ValueError:
            continue

    urls = set()
    for match in URL.finditer(message):
        candidate = match.group().rstrip(".,;!?)")
        try:
            if urlsplit(candidate).hostname:
                urls.add(candidate)
        except ValueError:
            continue

    return {
        "ips": sorted(ips),
        "emails": sorted(set(EMAIL.findall(message))),
        "usernames": sorted({
            match.group(1).rstrip(".")
            for match in USERNAME.finditer(message)
        }),
        "urls": sorted(urls),
    }
