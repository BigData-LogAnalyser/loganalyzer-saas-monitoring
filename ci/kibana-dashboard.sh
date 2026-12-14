#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
file=kibana/exports/loganalyzer-saas-dashboard.ndjson
id=$(sed -n 's/^KIBANA_DASHBOARD_ID=//p' .env.example)
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
http=(curl --noproxy '*' --max-time 90 -sS)
port=15602
target=staging
if [[ ${1:-} == install-production ]]; then
  port=25602
  target=production
fi
api=http://127.0.0.1:$port/api/saved_objects

export_dashboard() {
  "${http[@]}" -f -H 'kbn-xsrf: export' -H 'Content-Type: application/json' \
    --data "{\"objects\":[{\"type\":\"dashboard\",\"id\":\"$id\"}],\"includeReferencesDeep\":true}" \
    "http://127.0.0.1:$1/api/saved_objects/_export" -o "$2"
}

check_dashboard() {
  python3 - "$1" "$id" "$2" <<'PY'
import json, sys
path, key, mode = sys.argv[1:]
with open(path, encoding="utf8") as f:
    rows = [json.loads(line) for line in f if line.strip()]
if not rows or rows[-1].get("missingRefCount") != 0 or rows[-1].get("excludedObjectsCount", 0):
    sys.exit("Export incomplet ou références manquantes.")
objects = {(r["type"], r["id"]): r for r in rows[:-1]}
if len(objects) != rows[-1].get("exportedCount") or ("dashboard", key) not in objects:
    sys.exit("Dashboard absent ou export invalide.")
dashboard = objects["dashboard", key]
panels = json.loads(dashboard["attributes"]["panelsJSON"])
print("Panneaux :", len(panels))
if mode == "backup":
    sys.exit(0)
views = [r for (t, _), r in objects.items() if t == "index-pattern"]
if len(views) != 1 or views[0]["attributes"]["title"] != "loganalyzer-logs-*":
    sys.exit("Vue de données inattendue.")
if any(t not in ("lens", "index-pattern", "dashboard") or
       (t == "dashboard" and k != key) for t, k in objects):
    sys.exit("Objet supplémentaire inattendu. Vérifier l’export avant import.")
titles = set()
refs = {r["name"]:r["id"] for r in dashboard["references"] if r["type"] == "lens"}
for p in panels:
    if p.get("type") != "lens":
        sys.exit("Panneau autre que Lens.")
    config = p.get("embeddableConfig", {})
    ref = p.get("panelRefName", "")
    lid = config.get("savedObjectId") or refs.get(p["panelIndex"]+":"+ref) or refs.get(ref)
    attrs = objects["lens",lid]["attributes"] if lid else config.get("attributes", {})
    title = attrs.get("title") or p.get("title")
    print("-", title)
    if not title or title in titles:
        sys.exit("Titre manquant ou dupliqué.")
    titles.add(title)
if len(titles) != 6:
    sys.exit("Six visualisations attendues. Vérifier le dashboard enregistré sur le port 5602.")
PY
}

case "${1:-}" in
  export)
    git diff --quiet HEAD -- "$file" || { echo "Export local modifié. Le conserver avant de continuer."; exit 1; }
    export_dashboard 5602 "$tmp/dev.ndjson"
    check_dashboard "$tmp/dev.ndjson" six
    cp "$tmp/dev.ndjson" "$file"
    echo "Export validé dans $file" ;;
  install|install-production)
    check_dashboard "$file" six
    status=$("${http[@]}" -o /dev/null -w '%{http_code}' "$api/dashboard/$id")
    case "$status" in
      200)
        export_dashboard "$port" "$tmp/old.ndjson"
        check_dashboard "$tmp/old.ndjson" backup
        backups="$HOME/.local/state/loganalyzer/kibana"
        mkdir -p "$backups"
        backup=$(mktemp "$backups/$target-XXXXXXXX.ndjson")
        cp "$tmp/old.ndjson" "$backup"
        echo "Sauvegarde : $backup" ;;
      404) echo "Premier import du dashboard" ;;
      *) echo "Kibana $target HTTP $status" >&2; exit 1 ;;
    esac
    "${http[@]}" -f -H "kbn-xsrf: $target" -F "file=@$file" "$api/_import?overwrite=true" |
      python3 -c 'import json,sys; r=json.load(sys.stdin); sys.exit(0 if r.get("success") else str(r.get("errors","Import refusé")))'
    export_dashboard "$port" "$tmp/after.ndjson"
    check_dashboard "$file" six > "$tmp/expected"
    check_dashboard "$tmp/after.ndjson" six > "$tmp/received"
    diff -u "$tmp/expected" "$tmp/received"
    echo "Six panneaux vérifiés sur le port $port." ;;
  *) echo "Usage : $0 export|install|install-production"; exit 2 ;;
esac
