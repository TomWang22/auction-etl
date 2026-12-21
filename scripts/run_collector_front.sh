#!/usr/bin/env bash
# Keep the ASGI app on loopback h2c :8503 and Caddy HTTPS/HTTP2 on :8501.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

API_HOST="${AUCTION_API_HOST:-127.0.0.1}"
API_PORT="${AUCTION_API_PORT:-8503}"

cleanup() {
  if [[ -n "${API_PID:-}" ]] && kill -0 "$API_PID" 2>/dev/null; then
    kill "$API_PID" 2>/dev/null || true
    wait "$API_PID" 2>/dev/null || true
  fi
}
trap cleanup EXIT INT TERM

if [[ -x "$ROOT/.venv/bin/python" ]]; then
  PYTHON="$ROOT/.venv/bin/python"
else
  PYTHON="python3"
fi

"$PYTHON" "$ROOT/scripts/run_web_api.py" \
  --host "$API_HOST" \
  --port "$API_PORT" \
  --http &
API_PID=$!

for _ in $(seq 1 40); do
  if curl --silent --fail --max-time 1 "http://${API_HOST}:${API_PORT}/api/health" >/dev/null 2>&1; then
    break
  fi
  if ! kill -0 "$API_PID" 2>/dev/null; then
    echo "Hypercorn exited before becoming healthy on ${API_HOST}:${API_PORT}" >&2
    exit 1
  fi
  sleep 0.25
done

"$ROOT/scripts/run_caddy.sh"
