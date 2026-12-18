"""Exclure uniquement les champs de recherche recalculés par Elasticsearch."""
from copy import deepcopy


def without_search_fields(document):
    result = deepcopy(document)
    metadata = result.get("loganalyzer")
    if isinstance(metadata, dict):
        metadata.pop("search_text", None)
        metadata.pop("search_values", None)
    return result
