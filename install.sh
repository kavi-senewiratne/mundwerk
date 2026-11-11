#!/usr/bin/env bash
# Richtet die systemd-Benutzerdienste ein (Server + Tagesbericht-Timer).
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
UNIT_DIR="$HOME/.config/systemd/user"
mkdir -p "$UNIT_DIR"

DISPLAY_NOW="${DISPLAY:-:1}"
for f in mach-das.service mach-das-bericht.service mach-das-bericht.timer; do
  sed "s|^Environment=DISPLAY=.*|Environment=DISPLAY=$DISPLAY_NOW|; s|%h/software-development/sprachdiktat|$HERE|g" \
    "$HERE/systemd/$f" > "$UNIT_DIR/$f"
done

systemctl --user daemon-reload
systemctl --user enable --now mach-das.service
systemctl --user enable --now mach-das-bericht.timer
echo
systemctl --user --no-pager status mach-das.service | head -5
systemctl --user --no-pager list-timers mach-das-bericht.timer | head -3
echo
echo "Erweiterung laden: chrome://extensions → Entwicklermodus → „Entpackte Erweiterung laden“ → $HERE/extension"
