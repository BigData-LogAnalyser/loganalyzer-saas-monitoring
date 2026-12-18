"""Regrouper les mêmes formulations en masquant certaines entités."""

import hashlib
from ipaddress import ip_address
import json
import re
import unicodedata


URL = re.compile(r"""https?://[^\s<>"']+""", re.IGNORECASE)
EMAIL = re.compile(
    r"(?<![\w.+-])[A-Za-z0-9._%+-]+@"
    r"(?:[A-Za-z0-9-]+\.)+[A-Za-z]{2,63}(?![\w-])"
)
USER = re.compile(
    r"\b(?:utilisateur|user|username)\s*[=:]\s*"
    r"([A-Za-z0-9][A-Za-z0-9_.-]{0,63})(?![\w.-])",
    re.IGNORECASE,
)
IP = re.compile(r"(?<![\w])[\da-fA-F:.]+(?![\w])")


def message_template(message):
    if not isinstance(message, str):
        raise TypeError("Un message texte est attendu.")

    text = URL.sub(" ENTITY_URL ", message)
    text = EMAIL.sub(" ENTITY_EMAIL ", text)
    text = USER.sub(" utilisateur=ENTITY_USER ", text)

    def replace_ip(match):
        candidate = match.group(0)
        value = candidate.rstrip(".")
        try:
            ip_address(value)
        except ValueError:
            return candidate
        return " ENTITY_IP " + candidate[len(value):]

    text = IP.sub(replace_ip, text)
    text = unicodedata.normalize("NFKC", text).casefold()
    return " ".join(text.split())


def group_document(document):
    """Conserver le contexte structuré pour éviter certaines fusions."""
    event = document.get("event", {})
    service = document.get("service", {})
    http = document.get("http", {})
    if not all(isinstance(value, dict) for value in (event, service, http)):
        raise ValueError("Structure ECS incorrecte.")

    response = http.get("response", {})
    if not isinstance(response, dict):
        raise ValueError("Structure HTTP incorrecte.")

    template = message_template(document.get("message"))
    if not template:
        raise ValueError("Message vide.")

    context = {
        "version": "entity-template-v1",
        "service": service.get("name"),
        "dataset": event.get("dataset"),
        "outcome": event.get("outcome"),
        "http_status_code": response.get("status_code"),
        "template": template,
    }
    encoded = json.dumps(
        context, sort_keys=True, ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")

    return {
        "id": hashlib.sha256(encoded).hexdigest(),
        "template": template,
        "method": "entity-template-v1",
    }
