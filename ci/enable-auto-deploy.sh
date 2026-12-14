#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
git fetch origin main
git diff --quiet FETCH_HEAD -- ci/auto_deploy.py ci/loganalyzer-staging.{timer,service} ci/enable-auto-deploy.sh ||
  { echo "Installer depuis la version fusionnée dans main." >&2; exit 1; }
docker info >/dev/null
python3 ci/auto_deploy.py --check
install -Dm644 ci/auto_deploy.py "$HOME/.local/lib/loganalyzer/auto_deploy.py"
units="$HOME/.config/systemd/user"
install -d "$units"
install -m644 ci/loganalyzer-staging.{timer,service} "$units/"
systemctl --user daemon-reload
systemctl --user enable --now loganalyzer-staging.timer
systemctl --user list-timers loganalyzer-staging.timer --no-pager
