#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
target=$1
shift
case "$target" in
  staging|production) ;;
  *) exit 2 ;;
esac
case "${1:-}" in
  prepare|verify|deploy|status|stop|model) ;;
  *) echo "Usage : $0 prepare|verify|deploy|status|stop [commit]" >&2; exit 2 ;;
esac
revision=$(git rev-parse --verify --end-of-options "${2:-origin/main}^{commit}")
# Ignorer les variables de développement exportées par le terminal.
while IFS='=' read -r key _; do
  if [[ $key =~ ^[A-Z_]+$ ]]; then unset "$key"; fi
done < .env.example
dashboard=install
if [[ $target == staging ]]; then
  export STAGING_REVISION="$revision" WEB_PORT=18000 KIBANA_PORT=15602
else
  export PRODUCTION_REVISION="$revision" WEB_PORT=28000 KIBANA_PORT=25602
  if [[ $1 == deploy ]]; then
    state="$HOME/.local/state/loganalyzer/production"
    if [[ ! /proc/$$/fd/8 -ef "$state/deploy.lock" ||
          "$PWD" != "$state/releases/$revision" || $(cat "$state/pending") != "$revision" ]]; then
      echo "Utiliser ci/production.sh deploy avec le SHA du staging." >&2
      exit 1
    fi
  fi
  dashboard=install-production
  unset LOGANALYZER_PENDING
  # Conserver les images locales déjà contrôlées en staging.
  export LOGANALYZER_RESTORE=1
fi
export KIBANA_PUBLIC_URL="http://localhost:$KIBANA_PORT"
export MONGODB_DATABASE="loganalyzer_$target"
umask 077
directory="$HOME/.config/loganalyzer"
secret="$directory/$target.env"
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
compose=(docker compose -p "loganalyzer-$target" --env-file .env.example --env-file "$secret"
         -f docker-compose.yml -f "compose.$target.yml" --profile kibana)
if [[ $1 == model ]]; then
  # Le modèle de test ne doit jamais afficher la vraie clé.
  export KIBANA_SAVED_OBJECTS_KEY=0000000000000000000000000000000000000000000000000000000000000000
  exec "${compose[@]}" config --format json
fi
"${compose[@]}" config --quiet
echo "Configuration de $target valide pour $revision"
if [[ $1 == prepare ]]; then
  "${compose[@]}" config --images
  exit 0
fi
case "$1" in
  status) exec "${compose[@]}" ps -a ;;
  stop) exec "${compose[@]}" stop ;;
esac

verify_images() {
  if [[ ${LOGANALYZER_RESTORE:-0} != 1 ]]; then
    bash ci/pull-retry.sh "${compose[@]}" pull webapp tracker live_worker || return 1
  fi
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
  if [[ $code != 2 || ${LOGANALYZER_RESTORE:-0} == 1 ]]; then exit "$code"; fi
  echo "Nouvelle tentative unique de téléchargement et de vérification." >&2
  verify_images || { echo "Déploiement bloqué." >&2; exit 1; }
fi
if [[ $target == production ]]; then
  python3 ci/production_nlp.py preflight "$revision"
fi
if [[ $1 == verify ]]; then exit 0; fi

# Les fichiers utilisés au démarrage doivent correspondre aux images.
if ! git diff --quiet "$revision" -- docker-compose.yml "compose.$target.yml" .env.example logstash elasticsearch kibana/exports; then
  echo "Configuration locale différente de celle du commit demandé." >&2
  exit 1
fi
if [[ $target == staging ]]; then
  python3 ci/staging_nlp.py preflight "$revision"
fi
command -v curl >/dev/null
up=("${compose[@]}" up -d --no-build --wait --wait-timeout 600)
bash ci/pull-retry.sh "${compose[@]}" pull --policy missing redis mongodb elasticsearch kafka logstash kibana
# La première modification du staging automatisé commence ici.
if [[ -n ${LOGANALYZER_PENDING:-} ]]; then
  printf '%s\n' "$revision" > "$LOGANALYZER_PENDING"
fi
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
bash ci/kibana-dashboard.sh "$dashboard"
http=(curl --noproxy '*' -sS --max-time 60)
"${up[@]}" --pull never webapp tracker live_worker
"${http[@]}" -f "http://127.0.0.1:$WEB_PORT/health" |
  python3 -c 'import json,sys; sys.exit(json.load(sys.stdin).get("status") != "ok")'
"${compose[@]}" ps -a
if [[ $target == staging ]]; then
  python3 ci/staging_nlp.py deploy "$revision"
else
  python3 ci/production_nlp.py deploy "$revision"
fi
echo "$target opérationnel sur http://localhost:$WEB_PORT et $KIBANA_PUBLIC_URL"
