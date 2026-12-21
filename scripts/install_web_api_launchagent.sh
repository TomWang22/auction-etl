#!/usr/bin/env bash
# Install / reload LaunchAgent so https://127.0.0.1:8501 stays up after Cursor quits.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
LABEL=com.auction-etl.web-api
SRC="$ROOT/scripts/${LABEL}.plist"
DST="$HOME/Library/LaunchAgents/${LABEL}.plist"

mkdir -p "$HOME/Library/LaunchAgents"
cp "$SRC" "$DST"

# Stop any ad-hoc listener so launchd owns the public and upstream ports.
for port in 8501 8503; do
  if lsof -nP -iTCP:"$port" -sTCP:LISTEN >/dev/null 2>&1; then
    kill $(lsof -t -iTCP:"$port" -sTCP:LISTEN) 2>/dev/null || true
  fi
done
sleep 1

launchctl bootout "gui/$(id -u)/${LABEL}" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$DST"
launchctl enable "gui/$(id -u)/${LABEL}" 2>/dev/null || true
launchctl kickstart -k "gui/$(id -u)/${LABEL}"

echo "Installed LaunchAgent ${LABEL}"
echo "Waiting for https://127.0.0.1:8501/api/health …"
for _ in $(seq 1 30); do
  if curl -sk --connect-timeout 1 "https://127.0.0.1:8501/api/health" | grep -q '"status":"ok"'; then
    curl -sk "https://127.0.0.1:8501/api/health"
    echo
    exit 0
  fi
  sleep 0.5
done
echo "Timed out waiting for health; check ~/Library/Logs/auction-etl-web-api.err.log" >&2
exit 1
