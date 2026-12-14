#!/usr/bin/env bash
# Contrôle statique du modèle fusionné, sans secrets ni démarrage de conteneurs.
set -euo pipefail
cd "$(dirname "$0")/.."
export STAGING_REVISION=$(git rev-parse HEAD)
export KIBANA_SAVED_OBJECTS_KEY=$(printf '%064d' 0)
docker compose -p loganalyzer-staging --env-file .env.example \
  -f docker-compose.yml -f compose.staging.yml --profile kibana config --format json |
python3 -c '
import json, sys
services = json.load(sys.stdin)["services"]
expected = dict.fromkeys("webapp tracker live_worker elasticsearch mongodb redis kafka logstash kibana".split(),
                         "unless-stopped")
expected["kafka-init"] = "no"
actual = {key: value.get("restart", "no") for key, value in services.items()}
if actual != expected:
    sys.exit(f"Politiques de redémarrage inattendues {actual}")
print("OK : 9 services avec unless-stopped et kafka-init ponctuel.")
'
