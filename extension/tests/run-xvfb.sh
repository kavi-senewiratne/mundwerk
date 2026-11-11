#!/usr/bin/env bash
# Startet Xvfb, einen Server auf demselben Display (Port 7732) und den @xvfb-Playwright-Test.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
export DISPLAY=:99
export MACHDAS_PORT=7732
DATA_DIR="$(mktemp -d)"

Xvfb :99 -screen 0 1280x800x24 >/dev/null 2>&1 &
XVFB_PID=$!
sleep 1
(cd "$ROOT/server" && exec .venv/bin/python -m sprachdiktat --port "$MACHDAS_PORT" --data-dir "$DATA_DIR" >"$DATA_DIR/server.log" 2>&1) &
SERVER_PID=$!
cleanup() {
  kill "$SERVER_PID" "$XVFB_PID" 2>/dev/null || true
  echo "--- Server-Log (letzte Zeilen) ---"; tail -n 15 "$DATA_DIR/server.log" || true
}
trap cleanup EXIT

cd "$HERE/.."
npx playwright test --project=xvfb "$@"
