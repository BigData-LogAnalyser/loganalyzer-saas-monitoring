#!/usr/bin/env bash
set -euo pipefail

cd "$(git rev-parse --show-toplevel)"
revision=$(git rev-parse --verify HEAD)
webapp="loganalyzer-webapp:$revision"
tracker="loganalyzer-tracker:$revision"
live_worker="loganalyzer-live-worker:$revision"
labels=(--label "org.opencontainers.image.revision=$revision")
if [[ -n "${GITHUB_REPOSITORY:-}" ]]; then
  labels+=(--label "org.opencontainers.image.source=https://github.com/$GITHUB_REPOSITORY")
fi

docker build "${labels[@]}" --tag "$webapp" app
docker build "${labels[@]}" --tag "$tracker" tracker
docker build "${labels[@]}" --tag "$live_worker" --file live_worker/Dockerfile .

docker run --rm --network none "$webapp" python -c \
  'from main import app; response = app.test_client().get("/health"); assert response.status_code == 200 and response.json["status"] == "ok"'
docker run --rm --network none -e ELASTICSEARCH_HOST=elasticsearch -e ELASTICSEARCH_PORT=9200 \
  "$tracker" python -c 'from main import process_import; assert callable(process_import)'
docker run --rm --network none "$live_worker" python -c \
  'from main import run_simulation; assert callable(run_simulation)'

nlp_worker="loganalyzer-nlp:$revision"
docker build "${labels[@]}" --tag "$nlp_worker" \
  --file ml/Dockerfile.runtime .

# Contrôle hors réseau, sans modèles ni accès aux données.
docker run --rm --network none "$nlp_worker" python -c \
  'import joblib, sklearn, sentence_transformers; import ml.enrichment; import nlp_request_worker; assert nlp_request_worker.EXPECTED_CLUSTER == "loganalyzer-ml"'

printf 'Images vérifiées pour le commit %s\n' "$revision"
