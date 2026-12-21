#!/usr/bin/env bash
# One command for local Collector Review.
#
# Ensures Colima + Postgres on 127.0.0.1:5544 (create if missing), restores
# the latest warehouse dump when the volume is empty, then keeps
# https://localhost:8501 up. Never treats an empty warehouse as success.
#
# Usage:
#   ./scripts/start-local.sh
#   ./scripts/start-local.sh --foreground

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

APP_HOST="127.0.0.1"
APP_PORT="8501"
API_PORT="${AUCTION_API_PORT:-8503}"
STREAMLIT_PORT="${AUCTION_STREAMLIT_PORT:-8502}"
# react = FastAPI+SPA on 8501 (Streamlit retired)
# dual  = FastAPI on 8501 + Streamlit HTTP on 8502 (proxy leftovers)
# streamlit = legacy Streamlit TLS on 8501
# react = FastAPI+SPA on 8501. Use AUCTION_UI_MODE=streamlit for the legacy UI.
UI_MODE="${AUCTION_UI_MODE:-react}"
APP_URL="https://localhost:${APP_PORT}"
if [[ "$UI_MODE" == "streamlit" ]]; then
  HEALTH_URL="${APP_URL}/_stcore/health"
else
  HEALTH_URL="${APP_URL}/api/health"
fi

DB_HOST="127.0.0.1"
DB_PORT="${AUCTION_DB_PORT:-5544}"
DB_NAME="${POSTGRES_DB:-auction_warehouse}"
DB_USER="${POSTGRES_USER:-auction}"
DB_PASSWORD="${AUCTION_DB_PASSWORD:-${POSTGRES_PASSWORD:-auction}}"

DOCKER_CONTEXT_NAME="${DOCKER_CONTEXT_NAME:-colima}"
COMPOSE_PROJECT_NAME="${COMPOSE_PROJECT_NAME:-auction-etl}"
COMPOSE_FILE="${AUCTION_COMPOSE_FILE:-compose.auction-etl.yml}"
COMPOSE_ENV_FILE="${AUCTION_COMPOSE_ENV_FILE:-.env.auction-etl.private}"
DATABASE_SERVICE="${AUCTION_DATABASE_SERVICE:-db}"
PREFERRED_CONTAINER="${AUCTION_DB_CONTAINER:-auction-etl-db-1}"
COLIMA_CPUS="${COLIMA_CPUS:-4}"
COLIMA_MEMORY="${COLIMA_MEMORY:-4}"
COLIMA_DISK="${COLIMA_DISK:-60}"
BACKUP_BASE="${REPO_ROOT}/output/backups"

LOG_DIR="${REPO_ROOT}/logs/collector-ui"
LOG_PATH="${LOG_DIR}/start-local.log"
PID_PATH="${LOG_DIR}/start-local.pid"
CERT_FILE="${REPO_ROOT}/.streamlit/certs/localhost.pem"
KEY_FILE="${REPO_ROOT}/.streamlit/certs/localhost-key.pem"

export DATABASE_URL="${DATABASE_URL:-postgresql+psycopg://${DB_USER}:${DB_PASSWORD}@${DB_HOST}:${DB_PORT}/${DB_NAME}}"
export AUCTION_ENV="${AUCTION_ENV:-development}"
export OIDC_ENV="${OIDC_ENV:-development}"
export OIDC_REDIRECT_URI="${OIDC_REDIRECT_URI:-https://localhost:8501/oauth2callback}"
export PGPASSWORD="${DB_PASSWORD}"
export PYTHONUNBUFFERED=1
# Local smoke/browser testing without Yahoo; ignored unless AUCTION_ENV=development.
export AUCTION_ALLOW_DEV_LOGIN="${AUCTION_ALLOW_DEV_LOGIN:-1}"
if [[ "$UI_MODE" == "dual" ]]; then
  export AUCTION_STREAMLIT_UPSTREAM="${AUCTION_STREAMLIT_UPSTREAM:-http://127.0.0.1:${STREAMLIT_PORT}}"
else
  unset AUCTION_STREAMLIT_UPSTREAM || true
fi

FOREGROUND=0
if [[ "${1:-}" == "--foreground" ]]; then
  FOREGROUND=1
elif [[ -n "${1:-}" ]]; then
  echo "Usage: $0 [--foreground]" >&2
  exit 2
fi

fail() {
  echo "ERROR: $*" >&2
  exit 1
}

# pg_isready against the existing warehouse. A refused connection means
# the container is stopped, not that a new database should be created.
postgres_ready() {
  pg_isready -h "$DB_HOST" -p "$DB_PORT" -U "$DB_USER" -d "$DB_NAME" >/dev/null 2>&1
}

# HTTPS health check. --insecure accepts the local mkcert certificate
# even when curl's trust store does not.
app_ready() {
  curl --silent --fail --max-time 3 --insecure "$HEALTH_URL" >/dev/null 2>&1
}

port_busy() {
  lsof -nP -iTCP:"$APP_PORT" -sTCP:LISTEN >/dev/null 2>&1
}

# True when the listener on APP_PORT is our local UI with OIDC env.
# A bare `streamlit run` without AUCTION_ENV defaults OIDC to production and
# shows "OIDC_REDIRECT_URI is required…" even though /_stcore/health is 200.
local_streamlit_env_ok() {
  local pid env_blob cmd body
  pid="$(lsof -nP -iTCP:"$APP_PORT" -sTCP:LISTEN -t 2>/dev/null | head -1 || true)"
  [[ -n "$pid" ]] || return 1

  if [[ "$UI_MODE" != "streamlit" ]]; then
    # Prefer the React health payload — works even when ps cannot read argv/env
    # (sandboxed callers) and distinguishes FastAPI from a leftover Streamlit.
    body="$(curl --silent --max-time 3 --insecure "$HEALTH_URL" 2>/dev/null || true)"
    [[ "$body" == *"auction-etl-web-api"* ]] || return 1
    return 0
  fi

  # macOS: ps -E -ww prints argv then KEY=value pairs. Do not use -o command=
  # alone — long env blocks get truncated before AUCTION_ENV appears.
  env_blob="$(ps -E -ww -p "$pid" 2>/dev/null || true)"
  [[ "$env_blob" == *"AUCTION_ENV=development"* ]] || return 1
  [[ "$env_blob" == *"OIDC_REDIRECT_URI="* ]] || return 1
  cmd="$(ps -ww -p "$pid" -o command= 2>/dev/null || true)"
  _is_collector_streamlit_cmd "$cmd" || return 1
  return 0
}

streamlit_sidecar_ready() {
  curl --silent --fail --max-time 3 \
    "http://127.0.0.1:${STREAMLIT_PORT}/_stcore/health" >/dev/null 2>&1
}

_is_collector_streamlit_cmd() {
  case "$1" in
    *streamlit*collector_review*|*streamlit*app/collector_review*)
      return 0
      ;;
  esac
  return 1
}

# Drop a Streamlit on APP_PORT that is missing local OIDC env so start-local
# can replace it. Foreign non-Streamlit listeners are left alone.
replace_broken_local_streamlit() {
  local pid cmd
  pid="$(lsof -nP -iTCP:"$APP_PORT" -sTCP:LISTEN -t 2>/dev/null | head -1 || true)"
  [[ -n "$pid" ]] || return 0
  if local_streamlit_env_ok; then
    return 0
  fi
  cmd="$(ps -ww -p "$pid" -o command= 2>/dev/null || true)"
  if _is_collector_streamlit_cmd "$cmd"; then
      echo "Replacing Streamlit pid ${pid} on :${APP_PORT} (missing local OIDC env)."
      kill "$pid" 2>/dev/null || true
      sleep 1
      if kill -0 "$pid" 2>/dev/null; then
        kill -9 "$pid" 2>/dev/null || true
        sleep 1
      fi
      return 0
  fi
  echo "Port ${APP_PORT} is busy (pid ${pid}) without local OIDC env; leaving it alone."
}

docker_cmd() {
  docker --context "$DOCKER_CONTEXT_NAME" "$@"
}

# Prefer the known container name. Fall back to the compose service
# label only when exactly one container matches.
find_database_container() {
  local id name
  local candidates=()
  while IFS= read -r id; do
    [[ -n "$id" ]] || continue
    name="$(docker_cmd inspect --format '{{.Name}}' "$id" | sed 's#^/##')"
    if [[ "$name" == "$PREFERRED_CONTAINER" ]]; then
      printf '%s\n' "$id"
      return 0
    fi
    candidates+=("$id")
  done < <(docker_cmd ps -aq --filter "label=com.docker.compose.project=${COMPOSE_PROJECT_NAME}" --filter "label=com.docker.compose.service=${DATABASE_SERVICE}")

  if [[ "${#candidates[@]}" -eq 1 ]]; then
    printf '%s\n' "${candidates[0]}"
    return 0
  fi
  if [[ "${#candidates[@]}" -gt 1 ]]; then
    fail "More than one ${COMPOSE_PROJECT_NAME}/${DATABASE_SERVICE} container exists. Nothing was started."
  fi
  return 1
}

warehouse_empty() {
  AUCTION_CHECK_DATABASE_URL="$DATABASE_URL" "${REPO_ROOT}/.venv/bin/python" - <<'PY'
import os
import sys
from auction_etl.services.local_warehouse_backup import warehouse_looks_empty

sys.exit(
    0
    if warehouse_looks_empty(database_url=os.environ["AUCTION_CHECK_DATABASE_URL"])
    else 1
)
PY
}

resolve_latest_dump() {
  AUCTION_BACKUP_BASE="$BACKUP_BASE" "${REPO_ROOT}/.venv/bin/python" - <<'PY'
import os
from auction_etl.services.local_warehouse_backup import latest_dump_path
from pathlib import Path
path = latest_dump_path(Path(os.environ["AUCTION_BACKUP_BASE"]))
if path is None:
    raise SystemExit(1)
print(path)
PY
}

create_database_container() {
  local env_args=()
  if [[ -f "${REPO_ROOT}/${COMPOSE_ENV_FILE}" ]]; then
    env_args+=(--env-file "${REPO_ROOT}/${COMPOSE_ENV_FILE}")
  fi
  echo "Creating ${PREFERRED_CONTAINER} via compose (db only)..."
  docker_cmd compose \
    "${env_args[@]}" \
    -f "${REPO_ROOT}/${COMPOSE_FILE}" \
    -p "$COMPOSE_PROJECT_NAME" \
    up -d db
}

wait_postgres_ready() {
  local attempt
  for attempt in $(seq 1 60); do
    if postgres_ready; then
      echo "Postgres is up on ${DB_HOST}:${DB_PORT}/${DB_NAME}."
      return 0
    fi
    sleep 1
  done
  return 1
}

restore_latest_warehouse_dump() {
  local dump_path
  dump_path="$(resolve_latest_dump)" || {
    echo "No warehouse backup dump found under ${BACKUP_BASE}/auction-warehouse-*/5544-auction_warehouse.dump." >&2
    echo "Place a restore dump there, then re-run ./scripts/start-local.sh. Empty warehouse is not allowed." >&2
    return 1
  }
  echo "Restoring latest dump: ${dump_path}"
  pg_restore --no-owner --no-privileges \
    -h "$DB_HOST" -p "$DB_PORT" -U "$DB_USER" -d "$DB_NAME" \
    "$dump_path" || true
  # pg_restore can exit non-zero on benign notices; require warehouse.auction.
  if warehouse_empty; then
    echo "ERROR: pg_restore left an empty warehouse (auction table missing)." >&2
    return 1
  fi
  echo "Running alembic upgrade head..."
  (
    cd "$REPO_ROOT"
    export DATABASE_URL
    "${REPO_ROOT}/.venv/bin/alembic" upgrade head
  )
  echo "Enforcing local warehouse tuning..."
  "${REPO_ROOT}/scripts/enforce-local-warehouse-tuning.sh"
}

# Start or create Colima Postgres on 5544. Restore latest dump when empty.
# A wrong host port is left alone so a second database is not published.
ensure_postgres() {
  if postgres_ready; then
    if warehouse_empty; then
      echo "Postgres answers but the warehouse is empty. Restoring latest dump..."
      restore_latest_warehouse_dump || return 1
    else
      echo "Postgres is already up on ${DB_HOST}:${DB_PORT}/${DB_NAME}."
    fi
    return 0
  fi

  command -v colima >/dev/null 2>&1 || fail "Colima is not installed, and Postgres on port ${DB_PORT} is down."
  command -v docker >/dev/null 2>&1 || fail "Docker CLI is not installed, and Postgres on port ${DB_PORT} is down."
  command -v pg_restore >/dev/null 2>&1 || fail "pg_restore is required to restore the warehouse dump."

  if ! colima status >/dev/null 2>&1; then
    echo "Starting Colima (cpu=${COLIMA_CPUS} memory=${COLIMA_MEMORY} disk=${COLIMA_DISK})..."
    colima start --cpu "$COLIMA_CPUS" --memory "$COLIMA_MEMORY" --disk "$COLIMA_DISK"
  fi

  if ! docker context inspect "$DOCKER_CONTEXT_NAME" >/dev/null 2>&1; then
    echo "Docker context ${DOCKER_CONTEXT_NAME} missing; ensuring Colima docker context..."
    docker context use colima >/dev/null 2>&1 || true
    docker context inspect "$DOCKER_CONTEXT_NAME" >/dev/null 2>&1 ||
      fail "Docker context ${DOCKER_CONTEXT_NAME} does not exist."
  fi

  local container_id container_name binding host_port running
  container_id="$(find_database_container || true)"
  if [[ -z "$container_id" ]]; then
    create_database_container
    container_id="$(find_database_container || true)"
    [[ -n "$container_id" ]] || fail "Compose created no ${PREFERRED_CONTAINER} container."
  fi

  container_name="$(docker_cmd inspect --format '{{.Name}}' "$container_id" | sed 's#^/##')"
  binding="$(
    docker_cmd inspect --format '{{with index .NetworkSettings.Ports "5432/tcp"}}{{range .}}{{.HostPort}}{{println}}{{end}}{{end}}' "$container_id" |
      awk 'NF {print; exit}'
  )"
  host_port="${binding:-}"
  [[ "$host_port" == "$DB_PORT" ]] || {
    echo "Container ${container_name} publishes Postgres on ${host_port:-none}, not ${DB_PORT}. It was not recreated." >&2
    return 1
  }

  running="$(docker_cmd inspect --format '{{.State.Running}}' "$container_id")"
  if [[ "$running" != "true" ]]; then
    echo "Starting database container ${container_name}..."
    docker_cmd start "$container_id" >/dev/null
  fi

  if ! wait_postgres_ready; then
    docker_cmd logs --tail 80 "$container_id" || true
    echo "Postgres on port ${DB_PORT} did not become ready." >&2
    return 1
  fi

  if warehouse_empty; then
    restore_latest_warehouse_dump || return 1
  fi
  return 0
}

# Refuse to watch a process that is pointed at some other database.
verify_identity() {
  local identity
  identity="$(
    psql "postgresql://${DB_USER}:${DB_PASSWORD}@${DB_HOST}:${DB_PORT}/${DB_NAME}" \
      -At -v ON_ERROR_STOP=1 \
      -c "SELECT current_database() || '|' || current_user;"
  )"
  [[ "$identity" == "${DB_NAME}|${DB_USER}" ]] ||
    fail "Unexpected database identity: ${identity:-unavailable}"
}

# Yahoo's redirect is https://localhost:8501/oauth2callback, so the
# app is served with the mkcert pair under .streamlit/certs.
ensure_certs() {
  if [[ -f "$CERT_FILE" && -f "$KEY_FILE" ]]; then
    return 0
  fi
  command -v mkcert >/dev/null 2>&1 ||
    fail "TLS certs are missing at .streamlit/certs and mkcert is not installed."
  mkdir -p "${REPO_ROOT}/.streamlit/certs"
  mkcert -install
  mkcert \
    -cert-file "$CERT_FILE" \
    -key-file "$KEY_FILE" \
    localhost 127.0.0.1 ::1
}

run_streamlit_legacy() {
  set +u
  # shellcheck disable=SC1091
  source "${REPO_ROOT}/.venv/bin/activate"
  set -u
  python -m streamlit run app/collector_review.py \
    --server.address "$APP_HOST" \
    --server.port "$APP_PORT" \
    --server.headless true \
    --server.sslCertFile "$CERT_FILE" \
    --server.sslKeyFile "$KEY_FILE" \
    --browser.gatherUsageStats false
}

run_streamlit_sidecar() {
  set +u
  # shellcheck disable=SC1091
  source "${REPO_ROOT}/.venv/bin/activate"
  set -u
  python -m streamlit run app/collector_review.py \
    --server.address "127.0.0.1" \
    --server.port "$STREAMLIT_PORT" \
    --server.headless true \
    --browser.gatherUsageStats false
}

run_web_api() {
  set +u
  # shellcheck disable=SC1091
  source "${REPO_ROOT}/.venv/bin/activate"
  set -u
  python "${REPO_ROOT}/scripts/run_web_api.py" \
    --host "$APP_HOST" \
    --port "$API_PORT" \
    --http
}

run_caddy() {
  bash "${REPO_ROOT}/scripts/run_caddy.sh"
}

ensure_caddy() {
  command -v caddy >/dev/null 2>&1 ||
    fail "Caddy is required for HTTPS HTTP/2 on :8501. Install with: brew install caddy"
}

ensure_web_dist() {
  command -v npm >/dev/null 2>&1 || {
    [[ -f "${REPO_ROOT}/web/dist/index.html" ]] && return 0
    fail "web/dist is missing and npm is not installed."
  }
  local needs_build=0
  if [[ ! -f "${REPO_ROOT}/web/dist/index.html" ]]; then
    needs_build=1
  elif [[ -n "$(find "${REPO_ROOT}/web/src" "${REPO_ROOT}/web/index.html" "${REPO_ROOT}/web/package.json" -newer "${REPO_ROOT}/web/dist/index.html" -print -quit 2>/dev/null)" ]]; then
    needs_build=1
  fi
  if [[ "$needs_build" -eq 1 ]]; then
    echo "Building React SPA (web/dist)..."
    (cd "${REPO_ROOT}/web" && npm install && npm run build)
  fi
}

# Stay up. If Postgres drops, recreate/start it (and restore if empty).
# If the UI exits and port 8501 is free, start it again.
# A foreign process already bound to 8501 is not killed.
supervise() {
  cd "$REPO_ROOT"
  local streamlit_pid=""
  while true; do
    if ! postgres_ready; then
      echo "$(date -Iseconds) Postgres is down. Bringing the local warehouse back."
      if ! ensure_postgres; then
        sleep 5
        continue
      fi
    fi

    if [[ "$UI_MODE" == "dual" ]]; then
      if ! streamlit_sidecar_ready; then
        if [[ -n "$streamlit_pid" ]] && kill -0 "$streamlit_pid" 2>/dev/null; then
          :
        else
          echo "$(date -Iseconds) Starting Streamlit sidecar on :${STREAMLIT_PORT}"
          set +e
          run_streamlit_sidecar &
          streamlit_pid=$!
          set -e
        fi
      fi
    fi

    if app_ready && local_streamlit_env_ok; then
      sleep 5
      continue
    fi

    if port_busy; then
      replace_broken_local_streamlit
      if port_busy; then
        echo "$(date -Iseconds) Port ${APP_PORT} is busy and the app is not healthy. Leaving that process alone."
        sleep 5
        continue
      fi
    fi

    echo "$(date -Iseconds) Starting UI (${UI_MODE}) at ${APP_URL}"
    set +e
    if [[ "$UI_MODE" == "streamlit" ]]; then
      run_streamlit_legacy
    else
      ensure_web_dist
      run_web_api &
      local api_pid=$!
      run_caddy
      kill "$api_pid" 2>/dev/null || true
      wait "$api_pid" 2>/dev/null || true
    fi
    local status=$?
    set -e
    echo "$(date -Iseconds) UI exited (${status}). Starting it again."
    sleep 2
  done
}

supervisor_alive() {
  [[ -f "$PID_PATH" ]] || return 1
  local pid
  pid="$(cat "$PID_PATH" 2>/dev/null || true)"
  [[ -n "$pid" ]] || return 1
  kill -0 "$pid" 2>/dev/null
}

mkdir -p "$LOG_DIR"
[[ -x "${REPO_ROOT}/.venv/bin/python" ]] || fail "Project virtualenv is missing at .venv."

echo "Auction ETL local start"
echo "Database: ${DB_HOST}:${DB_PORT}/${DB_NAME}"
echo "App:      ${APP_URL}"
echo "UI mode:  ${UI_MODE}"
case "$UI_MODE" in
  react|dual|streamlit) ;;
  *) fail "AUCTION_UI_MODE must be react, dual, or streamlit (got ${UI_MODE})" ;;
esac

ensure_postgres || exit 1
verify_identity
ensure_certs
if [[ "$UI_MODE" != "streamlit" ]]; then
  ensure_caddy
  ensure_web_dist
fi
replace_broken_local_streamlit

if [[ "$FOREGROUND" -eq 1 ]]; then
  echo "Watching in the foreground. Ctrl-C stops the watcher."
  supervise
  exit 0
fi

if supervisor_alive; then
  echo "Watcher is already running (pid $(cat "$PID_PATH"))."
  # Watcher may be looping on a bad listener; nudge a replace now.
  replace_broken_local_streamlit
else
  nohup "$0" --foreground >>"$LOG_PATH" 2>&1 &
  echo $! >"$PID_PATH"
  echo "Watcher pid: $(cat "$PID_PATH")"
  echo "Log: ${LOG_PATH}"
fi

ready=0
for _ in $(seq 1 90); do
  if app_ready && local_streamlit_env_ok; then
    ready=1
    break
  fi
  sleep 1
done

if [[ "$ready" -ne 1 ]]; then
  echo "UI did not answer ${HEALTH_URL} with local OIDC env." >&2
  echo "Log: ${LOG_PATH}" >&2
  tail -80 "$LOG_PATH" >&2 || true
  exit 1
fi

echo "UI is up (${UI_MODE}): ${APP_URL}"
echo "Health: ${HEALTH_URL}"
echo "If the UI or Postgres stops, the watcher starts them again."
