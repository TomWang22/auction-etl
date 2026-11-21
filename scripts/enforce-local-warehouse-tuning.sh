#!/usr/bin/env bash
# Apply idempotent local warehouse ANALYZE / tuning after restore.
#
# Usage:
#   ./scripts/enforce-local-warehouse-tuning.sh
#
# Defaults match local authority: 127.0.0.1:5544/auction_warehouse.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
cd "$REPO_ROOT"

PGHOST="${PGHOST:-127.0.0.1}"
PGPORT="${PGPORT:-5544}"
PGUSER="${PGUSER:-auction}"
PGDATABASE="${PGDATABASE:-auction_warehouse}"
export PGPASSWORD="${PGPASSWORD:-${AUCTION_DB_PASSWORD:-auction}}"

SQL_FILE="${REPO_ROOT}/infra/db/local-warehouse-tuning.sql"
[[ -f "$SQL_FILE" ]] || {
  echo "ERROR: missing ${SQL_FILE}" >&2
  exit 1
}

command -v psql >/dev/null 2>&1 || {
  echo "ERROR: psql is required." >&2
  exit 1
}

identity="$(
  psql -h "$PGHOST" -p "$PGPORT" -U "$PGUSER" -d "$PGDATABASE" \
    -At -v ON_ERROR_STOP=1 \
    -c "SELECT current_database() || '|' || current_user;"
)"
[[ "$identity" == "${PGDATABASE}|${PGUSER}" ]] || {
  echo "ERROR: unexpected database identity: ${identity:-unavailable}" >&2
  exit 1
}

echo "Enforcing local warehouse tuning on ${PGHOST}:${PGPORT}/${PGDATABASE}"
psql -h "$PGHOST" -p "$PGPORT" -U "$PGUSER" -d "$PGDATABASE" \
  -v ON_ERROR_STOP=1 \
  -f "$SQL_FILE"

echo "Key GUCs:"
psql -h "$PGHOST" -p "$PGPORT" -U "$PGUSER" -d "$PGDATABASE" \
  -P pager=off \
  -c "SELECT name, setting, unit
      FROM pg_settings
      WHERE name IN (
        'shared_buffers',
        'work_mem',
        'maintenance_work_mem',
        'effective_cache_size',
        'random_page_cost',
        'max_connections'
      )
      ORDER BY name;"

echo "Local warehouse tuning enforce complete."
