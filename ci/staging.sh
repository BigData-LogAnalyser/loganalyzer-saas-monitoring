#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
case "${1:-}" in
  prepare|verify) ;;
  *) echo "Usage : $0 prepare|verify [commit]" >&2; exit 2 ;;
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
"${compose[@]}" pull webapp tracker live_worker
for service in webapp tracker live-worker; do
  image="ghcr.io/bigdata-loganalyser/loganalyzer-$service:$revision"
  actual=$(docker image inspect --format '{{index .Config.Labels "org.opencontainers.image.revision"}}' "$image")
  if [[ $actual != "$revision" ]]; then
    echo "Révision incorrecte pour $service. Vérification interrompue." >&2
    exit 1
  fi
  echo "$service vérifié"
done
