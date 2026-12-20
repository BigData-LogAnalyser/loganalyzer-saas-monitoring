"""Préparer le mapping NLP de la destination, sans modifier les logs."""
import argparse
import json
from pathlib import Path
import subprocess


ROOT = Path(__file__).resolve().parents[1]

REMOTE = r'''
from copy import deepcopy
from datetime import datetime, timezone
import json
from pathlib import Path
from urllib.request import Request, urlopen


def call(path, body=None):
    request = Request(
        "http://elasticsearch:9200" + path,
        data=None if body is None else json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
        method="GET" if body is None else "PUT",
    )
    with urlopen(request, timeout=30) as response:
        return json.load(response)


def normalized_mapping(value):
    """Un champ contenant des propriétés est implicitement un objet."""
    if isinstance(value, list):
        return [normalized_mapping(item) for item in value]
    if not isinstance(value, dict):
        return value
    result = {
        key: normalized_mapping(item) for key, item in value.items()
    }
    if "properties" in result:
        result.setdefault("type", "object")
    return result


if call("/").get("cluster_name") != expected_cluster:
    raise SystemExit("Cluster différent de la destination demandée.")

endpoint = "/_index_template/loganalyzer-logs-v1"
original = call(endpoint)["index_templates"][0]["index_template"]
updated = deepcopy(original)
fields = updated.setdefault("template", {}).setdefault(
    "mappings", {}
).setdefault("properties", {}).setdefault(
    "loganalyzer", {}
).setdefault("properties", {})
existing = fields.get("nlp")

if existing is not None and normalized_mapping(existing) != normalized_mapping(mapping):
    raise SystemExit("Mapping NLP différent : aucune modification.")

if normalized_mapping(existing) == normalized_mapping(mapping):
    print("DÉJÀ CONFORME : aucune modification nécessaire.")
else:
    fields["nlp"] = mapping
    if not apply:
        print("APERÇU : ajout du mapping NLP aux futurs index.")
    else:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        backup = Path("/state") / ("template-before-nlp-" + stamp + ".json")
        backup.write_text(
            json.dumps(original, indent=2), encoding="utf-8",
        )
        if call(endpoint)["index_templates"][0]["index_template"] != original:
            raise SystemExit("Modification concurrente : arrêt.")
        if not call(endpoint, updated).get("acknowledged"):
            raise SystemExit("Installation non confirmée.")
        stored = call(endpoint)["index_templates"][0]["index_template"]
        if normalized_mapping(stored) != normalized_mapping(updated):
            raise SystemExit("Vérification du template échouée.")
        print("INSTALLÉ : mapping des futurs index.")
        print("Sauvegarde :", backup)

# Préparer également les anciens index de logs, sans réécrire leurs documents.
import re

indices = call(
    "/loganalyzer-logs-*/_mapping?allow_no_indices=true&ignore_unavailable=true"
)
pending = {}
for index, definition in indices.items():
    if not re.fullmatch(r"loganalyzer-logs-\d{4}\.\d{2}\.\d{2}", index):
        continue
    current = definition["mappings"]
    existing = current.get("properties", {}).get(
        "loganalyzer", {}
    ).get("properties", {}).get("nlp")
    if existing is None:
        pending[index] = current
    elif normalized_mapping(existing) != normalized_mapping(mapping):
        raise SystemExit("Mapping NLP différent dans " + index + " : arrêt.")

print("Anciens index à préparer :", len(pending))
if apply and pending:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    backup = Path("/state") / ("indices-before-nlp-" + stamp + ".json")
    backup.write_text(
        json.dumps(pending, indent=2), encoding="utf-8",
    )
    for index in pending:
        body = {"properties": {
            "loganalyzer": {"properties": {"nlp": mapping}},
        }}
        if not call("/" + index + "/_mapping", body).get("acknowledged"):
            raise SystemExit("Mapping non confirmé : " + index)
        stored = call("/" + index + "/_mapping")[index]["mappings"]
        actual = stored["properties"]["loganalyzer"]["properties"].get("nlp")
        if normalized_mapping(actual) != normalized_mapping(mapping):
            raise SystemExit("Vérification du mapping échouée : " + index)
        print("PRÉPARÉ :", index)
    print("Sauvegarde :", backup)
elif pending:
    print("APERÇU uniquement : aucun ancien index modifié.")

print("Aucun document réécrit ; aucune analyse déclenchée.")
'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument(
        "--environment", choices=["staging", "production"],
        default="staging",
        help="Destination ; staging par défaut",
    )
    args = parser.parse_args()
    path = ROOT / "elasticsearch/mappings/nlp-v1.json"
    mapping = json.loads(path.read_text(encoding="utf-8"))
    if not {"policy_id", "source_sha256"} <= mapping.get("properties", {}).keys():
        raise SystemExit("Mapping NLP incomplet.")

    # Le conteneur et le cluster doivent correspondre à la destination.
    # Sans --apply, aucune écriture Elasticsearch n’est effectuée.
    code = (
        "expected_cluster = " + repr("loganalyzer-" + args.environment) + "\n"
        + "mapping = " + repr(mapping) + "\n"
        + "apply = " + repr(args.apply) + "\n"
        + REMOTE
    )
    subprocess.run([
        "docker", "exec", "-i",
        "loganalyzer-" + args.environment + "-nlp_worker-1",
        "python", "-",
    ], input=code, text=True, check=True)


if __name__ == "__main__":
    main()
