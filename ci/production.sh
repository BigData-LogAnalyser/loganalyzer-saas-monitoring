#!/usr/bin/env bash
# Promotion manuelle de la version actuellement saine du staging Ubuntu.
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
root="$HOME/.local/state/loganalyzer"
cd_state="$root/cd"
prod="$root/production"
mkdir -p "$prod/releases"
exec 8>"$prod/deploy.lock"
flock -n 8 || { echo "Production occupée."; exit 1; }
fail() { echo "$*" >&2; exit 1; }

case "${1:-}" in
  prepare) exec bash ci/stack.sh production prepare HEAD ;;
  status|stop)
    # Fonctionne aussi si le premier déploiement a échoué à mi-chemin.
    if [[ -s "$prod/current" ]]; then echo "Dernier succès : $(cat "$prod/current")"; fi
    if [[ -s "$prod/pending" ]]; then echo "Promotion inachevée : $(cat "$prod/pending")"; fi
    if [[ $1 == status ]]; then
      docker ps -a --filter label=com.docker.compose.project=loganalyzer-production
    else
      docker ps -q --filter label=com.docker.compose.project=loganalyzer-production |
        xargs -r docker stop -t 60
    fi
    exit 0 ;;
  check|deploy) ;;
  *) fail "Usage : bash ci/production.sh prepare|check|deploy SHA_COMPLET|status|stop" ;;
esac
[[ -s "$cd_state/current" ]] || fail "Aucun staging enregistré."
exec 9>"$cd_state/deploy.lock"
flock -n 9 || fail "Déploiement staging en cours. Réessayer après sa fin."
[[ ! -e "$cd_state/pending" && ! -e "$cd_state/rollback-failed" ]] || fail "Staging à vérifier."
sha=$(cat "$cd_state/current")
[[ $sha =~ ^[0-9a-f]{40}$ ]] || fail "SHA invalide."
echo "Version du staging : $sha"
if [[ $1 == deploy && ${2:-} != "$sha" ]]; then fail "Confirmer le SHA complet du staging."; fi
src="$cd_state/releases/$sha"
validate_copy() {
  [[ -d "$1/.git" && ! -L $1 ]] || fail "Copie absente : $1"
  [[ $(git -C "$1" rev-parse HEAD) == "${2:-$sha}" ]] || fail "Révision différente."
  local changes
  changes=$(git -C "$1" status --porcelain --ignored)
  [[ -z $changes ]] || fail "Copie modifiée : $1"
}
validate_copy "$src"
[[ -f "$src/compose.production.yml" ]] || fail "Attendre la version intégrant la production en staging."
for service in redis mongodb elasticsearch kafka logstash kibana webapp tracker live_worker; do
  container="loganalyzer-staging-$service-1"
  [[ $(docker inspect -f '{{.State.Health.Status}}' "$container") == healthy ]] ||
    fail "$service indisponible en staging."
  case "$service" in
    webapp|tracker|live_worker)
      tag="ghcr.io/bigdata-loganalyser/loganalyzer-${service//_/-}:$sha"
      expected=$(docker image inspect -f '{{.Id}}' "$tag")
      [[ -n $expected && $(docker inspect -f '{{.Image}}' "$container") == "$expected" ]] ||
        fail "Image différente du staging pour $service." ;;
  esac
done
# Vérifier aussi le quatrième composant applicatif du staging.
python3 - "$sha" <<'CHECK_NLP'
import json
import subprocess
import sys
from ci import staging_nlp

revision = sys.argv[1]
tag = "ghcr.io/bigdata-loganalyser/loganalyzer-nlp:" + revision
expected = json.loads(subprocess.check_output(
    ["docker", "image", "inspect", tag], text=True,
))[0]["Id"]
actual = staging_nlp.inspect("loganalyzer-staging-nlp_worker-1")
if actual["Image"] != expected:
    raise SystemExit("Image NLP différente de la version staging attendue.")
staging_nlp.wait_ready(revision)
print("Worker NLP staging vérifié.")
CHECK_NLP
curl --noproxy '*' -fsS --max-time 15 http://127.0.0.1:18000/health |
  python3 -c 'import json,sys; sys.exit(json.load(sys.stdin).get("status") != "ok")'
bash "$src/ci/stack.sh" production verify "$sha"
available=$(awk '/^MemAvailable:/ {print int($2/1024)}' /proc/meminfo)
echo "RAM disponible : $available Mio"
# Budget précédent, plus 2 Gio pour le worker NLP.
(( available >= 12288 )) || fail "Moins de 12 Gio disponibles. Libérer de la RAM puis réessayer."
if [[ $1 == check ]]; then echo "Précontrôles réussis. Aucun conteneur démarré."; exit 0; fi

release="$prod/releases/$sha"
if [[ ! -e $release ]]; then
  git clone --quiet --no-hardlinks "$src" "$release"
fi
validate_copy "$release"
# Autoriser Logstash à lire ses configurations.
# Conserver la protection des autres fichiers de production.
(
  cd "$release/logstash"
  for dir in pipeline scripts live; do
    [[ -d $dir && ! -L $dir ]] || fail "Répertoire Logstash invalide : $dir"
    chmod 755 "$dir"
  done
  for file in pipelines.yml pipeline/*.conf live/*.conf scripts/*.rb; do
    [[ -f $file && ! -L $file ]] || fail "Fichier Logstash invalide : $file"
    chmod 644 "$file"
  done
)
# Vérifier la copie précédente avant toute modification des services.
previous_sha=""
previous_release=""
if [[ -s "$prod/current" ]]; then
  previous_sha=$(cat "$prod/current")
  [[ $previous_sha =~ ^[0-9a-f]{40}$ ]] || fail "Ancienne révision invalide."
  previous_release="$prod/releases/$previous_sha"
  validate_copy "$previous_release" "$previous_sha"
  bash "$previous_release/ci/stack.sh" production verify "$previous_sha"
fi
[[ ! -e "$prod/pending" && ! -e "$prod/rollback-failed" ]] ||
  fail "État de production à examiner avant une nouvelle promotion."

# La copie de production est autonome. Libérer le timer du staging.
flock -u 9
printf '%s\n' "$sha" > "$prod/pending"

if bash "$release/ci/stack.sh" production deploy "$sha"; then
  mv "$prod/pending" "$prod/current"
  echo "Promotion réussie $sha"
  exit 0
fi

echo "Promotion échouée ; récupération de la production." >&2
printf '%s\n' "$sha" > "$prod/failed"
touch "$prod/rollback-failed"

if [[ -z $previous_sha ]]; then
  # Première installation : arrêter uniquement les conteneurs de production.
  containers=$(docker ps -q --filter label=com.docker.compose.project=loganalyzer-production)
  if [[ -n $containers ]]; then
    printf '%s\n' "$containers" | xargs -r docker stop -t 60
  fi
  rm -f "$prod/pending" "$prod/rollback-failed"
  fail "Première installation interrompue ; données conservées."
fi

# Une ancienne version sans intégration NLP ne doit pas conserver
# le nouveau worker en fonctionnement après restauration.
if [[ ! -f "$previous_release/ci/production_nlp.py" ]]; then
  names=$(docker container ls -a --format '{{.Names}}')
  if grep -qx 'loganalyzer-production-nlp_worker-1' <<< "$names"; then
    docker rm -f loganalyzer-production-nlp_worker-1
  fi
fi

printf '%s\n' "$previous_sha" > "$prod/pending"
if bash "$previous_release/ci/stack.sh" production deploy "$previous_sha"; then
  rm -f "$prod/pending" "$prod/rollback-failed"
  fail "Version précédente restaurée : $previous_sha. Promotion non validée."
fi

fail "Restauration échouée : intervention nécessaire. Marqueurs conservés."
