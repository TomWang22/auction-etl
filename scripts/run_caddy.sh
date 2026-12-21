#!/usr/bin/env bash
# Terminate Collector Review TLS on :8501 and speak HTTP/1.1, HTTP/2, and HTTP/3 to the browser.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
CADDY_BIN="${CADDY_BIN:-/opt/homebrew/bin/caddy}"

export AUCTION_TLS_CERT="${AUCTION_TLS_CERT:-$ROOT/.streamlit/certs/localhost.pem}"
export AUCTION_TLS_KEY="${AUCTION_TLS_KEY:-$ROOT/.streamlit/certs/localhost-key.pem}"

if [[ ! -x "$CADDY_BIN" ]]; then
  echo "Caddy is missing at $CADDY_BIN. Install with: brew install caddy" >&2
  exit 1
fi
if [[ ! -f "$AUCTION_TLS_CERT" || ! -f "$AUCTION_TLS_KEY" ]]; then
  echo "TLS certs missing at $AUCTION_TLS_CERT / $AUCTION_TLS_KEY" >&2
  exit 1
fi

exec "$CADDY_BIN" run --config "$ROOT/Caddyfile" --adapter caddyfile
