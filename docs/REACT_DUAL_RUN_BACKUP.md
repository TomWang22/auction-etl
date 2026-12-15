# React dual-run — warehouse snapshot before proxy cutover

**Required before enabling the TLS proxy on port 8501** (Streamlit moves to 8502, FastAPI+Vite serve migrated routes). This track does **not** change warehouse schema or run Alembic migrations. Snapshots protect against operator error only.

## Local warehouse (`127.0.0.1:5544/auction_warehouse`)

1. Confirm Postgres answers:

```bash
psql "postgresql://auction:auction@127.0.0.1:5544/auction_warehouse" \
  -At -c "SELECT current_database() || '|' || current_user;"
# expect: auction_warehouse|auction
```

2. Take an RP-style dump (newest-only retention under `output/backups/`):

```bash
./scripts/backup-auction-warehouse.sh
```

3. Verify the new folder contains the custom dump and table counts:

```bash
ls -la output/backups/auction-warehouse-*/5544-auction_warehouse.dump
tail -20 output/backups/auction-warehouse-*/manifest.txt
```

4. Optional restore drill (separate throwaway container or after intentional wipe only):

```bash
# Do not run against a healthy primary unless recovering.
# start-local restores the latest dump automatically when the volume is empty.
```

## Neon (if that environment is in play)

Only when you use a Neon `DATABASE_URL` for this app (not the default Colima warehouse):

1. In the Neon console, create a **branch** or **PITR snapshot** of the target database before flipping local proxy cutover that points at Neon.
2. Record the branch/snapshot id and timestamp in your ops notes.
3. Prefer read-only verification against the branch; do not run destructive SQL as part of this UI migration.

Env check (prints host only, never the password):

```bash
python - <<'PY'
import os
from urllib.parse import urlparse
url = os.environ.get("DATABASE_URL", "")
if not url:
    print("DATABASE_URL unset (local Colima defaults apply)")
else:
    p = urlparse(url.replace("postgresql+psycopg://", "postgresql://", 1))
    print(f"host={p.hostname} db={p.path.lstrip('/')}")
PY
```

## Cutover gate

Do **not** start dual-run (`./scripts/start-local.sh` with React proxy mode) until:

- [ ] Local `./scripts/backup-auction-warehouse.sh` succeeded in this session (or Neon snapshot id recorded)
- [ ] `https://localhost:8501/api/health` will be checked after start (no warehouse writes)
- [ ] Yahoo OIDC redirect remains `https://localhost:8501/oauth2callback`

## Rollback

1. Stop the dual-run watcher (`./scripts/restart-local.sh` or kill the pid under `output/local/`).
2. Set `AUCTION_UI_MODE=streamlit` (legacy: Streamlit binds 8501 with TLS again) and restart.
3. If the warehouse was damaged (should not happen from UI-only work), restore the dump from `output/backups/auction-warehouse-*` per [RUNBOOK.md](RUNBOOK.md) Colima wipe notes.
