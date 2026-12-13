#!/usr/bin/env bash
# Safe one-command local restart for Auction ETL.
#
# 1. Backs up auction_warehouse (RP-style dump + sql.gz + metadata TSVs)
# 2. Restarts Colima/Postgres + Collector Review via start-local.sh
#
# Never restarts without a successful backup when Postgres is reachable.
# If Postgres is already down, skips backup and relies on the newest
# dump under output/backups/ (start-local refuses an empty warehouse).
#
# Usage:
#   ./scripts/restart-local.sh
#   ./scripts/restart-local.sh --foreground
#   SKIP_BACKUP=1 ./scripts/restart-local.sh   # emergency only

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
cd "$REPO_ROOT"

if [[ -f "${REPO_ROOT}/.env.auction-etl.private" ]]; then
  set -a
  # shellcheck disable=SC1091
  source "${REPO_ROOT}/.env.auction-etl.private"
  set +a
fi

DB_HOST="127.0.0.1"
DB_PORT="${AUCTION_DB_PORT:-5544}"
DB_NAME="${POSTGRES_DB:-auction_warehouse}"
DB_USER="${POSTGRES_USER:-auction}"
DB_PASSWORD="${AUCTION_DB_PASSWORD:-${POSTGRES_PASSWORD:-auction}}"
export PGPASSWORD="${DB_PASSWORD}"

LOG_DIR="${REPO_ROOT}/logs/collector-ui"
PID_PATH="${LOG_DIR}/start-local.pid"
BACKUP_SCRIPT="${SCRIPT_DIR}/backup-auction-warehouse.sh"
START_SCRIPT="${SCRIPT_DIR}/start-local.sh"
SKIP_BACKUP="${SKIP_BACKUP:-0}"
FOREGROUND_ARGS=()

if [[ "${1:-}" == "--foreground" ]]; then
  FOREGROUND_ARGS=(--foreground)
elif [[ -n "${1:-}" ]]; then
  echo "Usage: $0 [--foreground]" >&2
  exit 2
fi

fail() {
  echo "ERROR: $*" >&2
  exit 1
}

postgres_ready() {
  pg_isready -h "$DB_HOST" -p "$DB_PORT" -U "$DB_USER" -d "$DB_NAME" >/dev/null 2>&1
}

stop_watcher() {
  local pid
  [[ -f "$PID_PATH" ]] || return 0
  pid="$(cat "$PID_PATH" 2>/dev/null || true)"
  [[ -n "$pid" ]] || return 0
  if kill -0 "$pid" 2>/dev/null; then
    echo "Stopping local watcher (pid ${pid})..."
    kill "$pid" 2>/dev/null || true
    for _ in $(seq 1 20); do
      kill -0 "$pid" 2>/dev/null || break
      sleep 0.25
    done
    if kill -0 "$pid" 2>/dev/null; then
      kill -9 "$pid" 2>/dev/null || true
    fi
  fi
  rm -f "$PID_PATH"
}

[[ -x "$BACKUP_SCRIPT" ]] || fail "Missing executable backup script: ${BACKUP_SCRIPT}"
[[ -x "$START_SCRIPT" ]] || fail "Missing executable start script: ${START_SCRIPT}"

echo "=== Auction ETL safe restart ==="
echo "Database: ${DB_HOST}:${DB_PORT}/${DB_NAME}"
echo

if [[ "$SKIP_BACKUP" == "1" ]]; then
  echo "SKIP_BACKUP=1 — skipping warehouse backup (emergency only)."
elif postgres_ready; then
  echo "Postgres is up. Taking a warehouse backup before restart..."
  "$BACKUP_SCRIPT"
  echo
else
  echo "Postgres is down — cannot take a fresh backup."
  echo "start-local will restore the newest dump under output/backups/ if the volume is empty."
  echo
fi

stop_watcher

echo "Starting local stack..."
exec "$START_SCRIPT" "${FOREGROUND_ARGS[@]}"
