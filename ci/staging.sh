#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
case "${1:-}" in
  prepare|verify|deploy|status|stop) ;;
  *) echo "Usage : $0 prepare|verify|deploy|status|stop [commit]" >&2; exit 2 ;;
esac
revision=$(git rev-parse --verify --end-of-options "${2:-origin/main}^{commit}")
# Ignorer les variables de développement exportées par le terminal.
while IFS='=' read -r key _; do
  if [[ $key =~ ^[A-Z_]+$ ]]; then unset "$key"; fi
done < .env.example
export STAGING_REVISION="$revision"
export WEB_PORT=18000 KIBANA_PORT=15602 KIBANA_PUBLIC_URL=http://localhost:15602
export MONGODB_DATABASE=loganalyzer_staging
umask 077
directory="$HOME/.config/loganalyzer"
secret="$directory/staging.env"
mkdir -p "$directory"
if [[ ! -e $secret ]]; then
  temp=$(mktemp "$directory/.key.XXXXXXXX")
  trap 'rm -f "$temp"' EXIT
  python3 -c 'import secrets; print("KIBANA_SAVED_OBJECTS_KEY=" + secrets.token_hex(32))' > "$temp"
  ln "$temp" "$secret"
fi
if [[ -L $secret || ! -f $secret || ! -O $secret ]] ||
   ! grep -qxE 'KIBANA_SAVED_OBJECTS_KEY=[0-9a-f]{64}' "$secret" ||
   [[ $(awk 'END {print NR}' "$secret") != 1 ]]; then
  echo "Fichier de clé invalide, conservé sans modification : $secret" >&2
  exit 1
fi
chmod 600 "$secret"
compose=(docker compose -p loganalyzer-staging --env-file .env.example --env-file "$secret"
         -f docker-compose.yml -f compose.staging.yml --profile kibana)
"${compose[@]}" config --quiet
echo "Configuration de staging valide pour $revision"
if [[ $1 == prepare ]]; then
  "${compose[@]}" config --images
  exit 0
fi
case "$1" in
  status) exec "${compose[@]}" ps -a ;;
  stop) exec "${compose[@]}" stop ;;
esac

verify_images() {
  "${compose[@]}" pull webapp tracker live_worker || return 1
  local service image actual
  for service in webapp tracker live-worker; do
    image="ghcr.io/bigdata-loganalyser/loganalyzer-$service:$revision"
    actual=$(docker image inspect --format '{{index .Config.Labels "org.opencontainers.image.revision"}}' "$image") || return 1
    if [[ $actual != "$revision" ]]; then
      echo "Révision incorrecte pour $service." >&2
      return 2
    fi
    echo "$service vérifié"
  done
}
if verify_images; then
  echo "Trois révisions conformes."
else
  code=$?
  if [[ $code != 2 ]]; then exit "$code"; fi
  echo "Nouvelle tentative unique de téléchargement et de vérification." >&2
  verify_images || { echo "Déploiement bloqué." >&2; exit 1; }
fi
if [[ $1 == verify ]]; then exit 0; fi

# Les fichiers utilisés au démarrage doivent correspondre aux images.
if ! git diff --quiet "$revision" -- docker-compose.yml .env.example logstash elasticsearch kibana/exports; then
  echo "Configuration locale différente de celle du commit demandé." >&2
  exit 1
fi
command -v curl >/dev/null
up=("${compose[@]}" up -d --no-build --wait --wait-timeout 420)
"${up[@]}" redis mongodb elasticsearch kafka
install_es() {
  "${compose[@]}" exec -T elasticsearch curl -fsS --max-time 45 \
    -X PUT -H 'Content-Type: application/json' --data-binary @- "http://localhost:9200/$1" < "$2" |
    python3 -c 'import json,sys; sys.exit(json.load(sys.stdin).get("acknowledged") is not True)'
}
install_es _ingest/pipeline/loganalyzer-ingested-v1 elasticsearch/pipelines/loganalyzer-ingested.json
install_es _index_template/loganalyzer-logs-v1 elasticsearch/templates/loganalyzer-logs.json
"${up[@]}" logstash
"${up[@]}" kibana
api="http://127.0.0.1:$KIBANA_PORT/api/saved_objects"
dashboard=$(sed -n 's/^KIBANA_DASHBOARD_ID=//p' .env.example)
url="$api/dashboard/$dashboard"
http=(curl --noproxy '*' -sS --max-time 60)
status=$("${http[@]}" -o /dev/null -w '%{http_code}' "$url")
case "$status" in
  200) echo "Dashboard existant conservé." ;;
  404)
    "${http[@]}" -f -H 'kbn-xsrf: staging' -F 'file=@kibana/exports/loganalyzer-saas-dashboard.ndjson' "$api/_import" |
      python3 -c 'import json,sys; r=json.load(sys.stdin); sys.exit(0 if r.get("success") else str(r.get("errors","Import refusé")))'
    "${http[@]}" -f "$url" >/dev/null ;;
  *) echo "Kibana a répondu HTTP $status" >&2; exit 1 ;;
esac
"${up[@]}" --pull never webapp tracker live_worker
"${http[@]}" -f "http://127.0.0.1:$WEB_PORT/health" |
  python3 -c 'import json,sys; sys.exit(json.load(sys.stdin).get("status") != "ok")'
"${compose[@]}" ps -a
echo "Staging opérationnel sur http://localhost:$WEB_PORT et $KIBANA_PUBLIC_URL"
