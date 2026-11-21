# Local recoverability (Colima + warehouse backup/restore)

**Date:** 2026-11-21  
**Status:** Approved for implementation planning  
**Scope:** Workstream A only (B–D purchase ingest / Record City / Discogs are separate specs)

## Problem

Local authority is PostgreSQL at `127.0.0.1:5544/auction_warehouse` under Colima + Docker Compose (`compose.auction-etl.yml`, container `auction-etl-db-1`).

`./scripts/start-local.sh` today is **resume-only**: start Colima if needed, find an existing DB container, start it. After a Colima **profile delete** (or first machine), there is no VM, volume, or container — so start-local fails and Streamlit dies with connection refused.

A wipe also destroys indexes and any applied DB tuning with the volume. Recovery must restore **data + schema objects (indexes)** and then enforce a small, idempotent tuning/ANALYZE pass — never leave an empty warehouse as “success.”

## Goals

1. One command (`./scripts/start-local.sh`) recovers from cold Colima / missing container / empty volume.
2. Recovery always restores the **latest** on-disk backup; empty DB is never accepted.
3. Successful marketplace refresh and collector shelf-add events write a new backup.
4. Retention keeps **only the newest** backup folder (prune all older `auction-warehouse-*` dirs after a successful new backup).
5. Backup/restore follow the proven record-platform dump pattern (adapted to one DB), including metadata and post-restore index/tuning enforcement.
6. Local refresh worker must not inherit Cursor seatbelt sandbox env.

## Non-goals (this spec)

- Headed eBay/Buyee purchase-history crawl (B)
- Record City bulk-lot invoice split (C)
- Discogs title-match robustness (D)
- Copying record-platform’s 11-DB / k3s / `ALTER SYSTEM` restart dance wholesale

## Reference pattern (record-platform)

Adapt ideas from `/Users/tom/record-platform/scripts/backup-rp-postgres-dbs.sh` and `docs/BACKUPS_AND_TUNING.md`:

| RP practice | Auction ETL adaptation |
|---|---|
| Custom-format `.dump` + plain `.sql.gz` | Keep; already in `backup-auction-warehouse.sh` |
| Metadata TSVs: extensions, pg_settings, schemas, table-counts | Keep; **add** `indexes.tsv` (user indexes) |
| Identity check before dump | Keep (`auction_warehouse\|auction`) |
| Docker `postgres:16-alpine` when host `pg_dump` mismatches | Keep |
| Manifest `ok` lines + file validation | Keep / tighten |
| Post-restore: enforce schemas + tuning idempotently | Add `scripts/enforce-local-warehouse-tuning.sh` (+ small SQL under `infra/db/`) |
| Backup failure ≠ silent success | Validate required artifacts; non-zero exit on backup script |

## Architecture

```text
start-local.sh
  ├─ ensure_colima (cpu/mem/disk from .env.auction-etl.private)
  ├─ ensure_docker_context (colima)
  ├─ ensure_postgres_container (compose up -d db if missing)
  ├─ if volume empty / no warehouse relations:
  │     require latest dump → pg_restore → alembic upgrade head
  │     → enforce-local-warehouse-tuning.sh
  ├─ verify_identity
  ├─ ensure_certs + supervise Streamlit
  └─ (unchanged) resume path when :5544 already healthy

backup triggers (async / best-effort log on failure)
  ├─ refresh job state → completed
  └─ collector confirms new shelf copies
       → backup-auction-warehouse.sh
       → prune older auction-warehouse-* folders (keep newest only)
```

## Components

### 1. `ensure_postgres` ladder (in `scripts/start-local.sh`)

Ordered steps when `pg_isready` on `127.0.0.1:5544` fails or identity is wrong:

1. Require `colima` + `docker` CLIs.
2. If Colima not running: `colima start --cpu/--memory/--disk` from `.env.auction-etl.private` (defaults: 4/4/60+).
3. Ensure Docker context `colima` exists and is used for compose.
4. If preferred container `auction-etl-db-1` missing:  
   `docker --context colima compose --env-file .env.auction-etl.private -f compose.auction-etl.yml -p auction-etl up -d db`  
   (DB service only — do not start the collector image.)
5. Wait until Postgres accepts connections (timeout with logs).
6. If warehouse is **empty** (no `warehouse.auction` / no user schemas beyond stock):  
   - Resolve latest backup dir under `output/backups/auction-warehouse-*` (lexicographic timestamp in dirname, fallback mtime).  
   - Require `5544-auction_warehouse.dump` non-empty; else **fail** with explicit message (never continue empty).  
   - `pg_restore --no-owner --no-privileges` into `auction_warehouse`.  
   - `alembic upgrade head`.  
   - Run `scripts/enforce-local-warehouse-tuning.sh`.
7. `verify_identity` as today.

Wrong host port on an existing container: still refuse to invent a second publisher (current safety).

### 2. Backup script upgrades (`scripts/backup-auction-warehouse.sh`)

Keep current outputs; harden toward RP:

- Preflight identity + connect retries (2–3 short attempts).
- Artifacts per backup folder:
  - `5544-auction_warehouse.dump`
  - `5544-auction_warehouse.sql.gz`
  - `5544-auction_warehouse-extensions.tsv`
  - `5544-auction_warehouse-pg_settings.tsv`
  - `5544-auction_warehouse-schemas.tsv`
  - `5544-auction_warehouse-table-counts.tsv`
  - **NEW** `5544-auction_warehouse-indexes.tsv` —  
    `schemaname, indexname, tablename, indexdef` from `pg_indexes` for non-system schemas.
- Manifest must list `ok` + paths; validation requires all artifacts non-empty.
- Optional later: extract tuning-only SQL from `.sql.gz` (ALTER DATABASE / CREATE INDEX / ANALYZE) into `tuning-extracted.sql` inside the folder — nice-to-have, not required for v1 if `indexes.tsv` + alembic + enforce script exist.

### 3. Rolling backup triggers

| Event | Behavior |
|---|---|
| `ops.refresh_job` reaches `completed` | Enqueue/run warehouse backup once per job id (idempotent). |
| Collector **adds** new shelf copies (confirm import / `save_owned_copy` create path) | Debounced backup (e.g. one run per process burst / 60s) so bulk confirms don’t spawn N dumps. |

Backup failures: log to `logs/runtime/` (or collector-ui log); **do not** fail the refresh/import UX. Surface in RUNBOOK.

After successful backup: delete every other `output/backups/auction-warehouse-*` directory; keep only the newest.

### 4. Post-restore tuning enforcement

New `scripts/enforce-local-warehouse-tuning.sh` + `infra/db/local-warehouse-tuning.sql` (idempotent):

- `CREATE EXTENSION IF NOT EXISTS` for any extension the app expects (from current DB / alembic needs; start from restored extensions.tsv expectations).
- Rely primarily on **alembic** for schema + indexes; enforce script:
  - Re-check critical indexes exist (`CREATE INDEX IF NOT EXISTS` only for hot paths that must survive even if an old dump predated a migration — prefer migrations as source of truth).
  - `ANALYZE` on hot relations: at least `warehouse.auction`, `warehouse.auction_detail`, `warehouse.owned_copy`, `warehouse.collection_bill`, `ops.refresh_job`, `ops.refresh_marketplace`.
  - Snapshot key GUCs into the log (shared_buffers, work_mem, etc.) for RUNBOOK diagnosis — do **not** require `ALTER SYSTEM` + container restart in v1 unless we already ship a compose-mounted `postgresql.conf`.

Compose note: if we later need lasting GUC changes, add them via compose command/config and document restart; v1 does not block recovery on that.

### 5. Worker sandbox hygiene

When `ensure_local_refresh_worker` spawns the worker, strip Cursor sandbox inheritance (`CURSOR_SANDBOX`, seatbelt-owned `TMPDIR` redirects, sandbox cache env vars) so writes under `~/.auction-etl/runtime/` succeed.

## Data flow

1. Operator runs `./scripts/start-local.sh` after Colima wipe.  
2. Colima + `auction-etl-db-1` created; empty volume detected.  
3. Latest `output/backups/auction-warehouse-*/5544-auction_warehouse.dump` restored.  
4. Alembic → enforce tuning/ANALYZE.  
5. Streamlit serves HTTPS `:8501` against restored warehouse.  
6. Later refresh completes → new backup folder → prune older folders.

## Error handling

| Failure | Result |
|---|---|
| No Colima / Docker | Hard fail with install hint |
| No backup when volume empty | Hard fail; print expected path pattern |
| `pg_restore` errors | Hard fail; leave logs; do not mark start-local success |
| Alembic / tuning script fails | Hard fail after restore (partial DB is worse than refusing UI) |
| Scheduled backup fails | Log only; refresh/import already succeeded |
| Port ≠ 5544 on existing container | Refuse recreate (unchanged) |

## Testing

- Unit: latest-backup picker; prune-keeps-newest; empty-volume detection heuristic.
- Script/integration (local): with a fixture mini-dump, simulate missing container → restore path → identity + index row present in `pg_indexes` + ANALYZE no-op success.
- Hook: completed refresh invokes backup once; shelf-add debounce invokes once.
- Regression: start-local when Postgres already up does not restore or wipe.

## Docs

- Update `README.md` / `docs/RUNBOOK.md`: wipe recovery = start-local + need a dump under `output/backups/`; backup triggers; retention newest-only.
- Point at this spec from ENGINEERING local authority row if useful (one line).

## Implementation order

1. Backup script: indexes.tsv + stricter validation.  
2. `enforce-local-warehouse-tuning.sh` + minimal SQL.  
3. start-local ensure ladder + restore-from-latest.  
4. Refresh + shelf-add backup hooks + prune.  
5. Worker sandbox strip.  
6. Tests + RUNBOOK.  
7. Manual cold test: stop/remove container volume (or document Colima recreate), run start-local, confirm non-empty UI.

## Follow-on workstreams (not this PR)

- **B** Headed + file purchase ingest (eBay / Buyee account)  
- **C** Record City JP bulk invoice → per-copy bills  
- **D** Discogs match robustness for shop title variants  

## Decisions locked

- Never boot empty warehouse as success.  
- Retention: **newest backup folder only**.  
- Backup after successful refresh **and** collector shelf-add (debounced).  
- Dump format aligned with record-platform single-DB subset + indexes metadata + post-restore enforce/ANALYZE.
