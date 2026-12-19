"""Préparer le mapping des futurs index staging, sans modifier les logs."""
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


if call("/").get("cluster_name") != "loganalyzer-staging":
    raise SystemExit("Cluster staging requis.")

endpoint = "/_index_template/loganalyzer-logs-v1"
original = call(endpoint)["index_templates"][0]["index_template"]
updated = deepcopy(original)
fields = updated.setdefault("template", {}).setdefault(
    "mappings", {}
).setdefault("properties", {}).setdefault(
    "loganalyzer", {}
).setdefault("properties", {})
existing = fields.get("nlp")

if existing is not None and existing != mapping:
    raise SystemExit("Mapping NLP différent : aucune modification.")

if existing == mapping:
    print("DÉJÀ CONFORME : aucune modification nécessaire.")
else:
    fields["nlp"] = mapping
    if not apply:
        print("APERÇU : ajout du mapping NLP aux futurs index staging.")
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
        if stored != updated:
            raise SystemExit("Vérification du template échouée.")
        print("INSTALLÉ : mapping des futurs index staging.")
        print("Sauvegarde :", backup)

print("Les index existants et les documents ne sont pas modifiés.")
'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    path = ROOT / "elasticsearch/mappings/nlp-v1.json"
    mapping = json.loads(path.read_text(encoding="utf-8"))
    if not {"policy_id", "source_sha256"} <= mapping.get("properties", {}).keys():
        raise SystemExit("Mapping NLP incomplet.")

    # Le nom du conteneur et le contrôle du cluster limitent cette commande
    # au staging. Aucune destination production n’est acceptée.
    code = (
        "mapping = " + repr(mapping) + "\n"
        + "apply = " + repr(args.apply) + "\n"
        + REMOTE
    )
    subprocess.run([
        "docker", "exec", "-i", "loganalyzer-staging-nlp_worker-1",
        "python", "-",
    ], input=code, text=True, check=True)


if __name__ == "__main__":
    main()
