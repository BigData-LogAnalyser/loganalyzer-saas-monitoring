#!/usr/bin/env bash
# Relancer uniquement les téléchargements en cas de panne réseau temporaire.
set -euo pipefail
[[ ${1:-} == docker && " $* " == *" pull "* ]] || exit 2
log=$(mktemp)
trap 'rm -f "$log"' EXIT
for delay in 10 30 0; do
  if "$@" 2>&1 | tee "$log"; then exit 0; fi
  if [[ $delay == 0 ]] || grep -Eiq 'unauthorized|denied|manifest unknown|x509:|no space left' "$log" ||
     ! grep -Eiq 'TLS handshake timeout|i/o timeout|connection reset by peer|temporary failure in name resolution|context deadline exceeded|unexpected EOF|502 Bad Gateway|503 Service Unavailable|504 Gateway Timeout' "$log"; then
    exit 1
  fi
  echo "Erreur réseau temporaire. Nouvelle tentative dans ${delay} s." >&2
  sleep "$delay"
done
