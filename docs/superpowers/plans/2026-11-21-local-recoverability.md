# Local Recoverability Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make `./scripts/start-local.sh` recreate Colima/Postgres when missing, restore the latest warehouse dump (never empty), enforce post-restore ANALYZE/tuning, and keep a rolling newest-only backup after successful refresh and shelf adds.

**Architecture:** Pure helpers in `auction_etl/services/local_warehouse_backup.py` own latest-dump discovery, prune, and debounce. Shell scripts (`backup-auction-warehouse.sh`, `enforce-local-warehouse-tuning.sh`, `start-local.sh`) call those helpers or stay thin wrappers. Refresh completion and shelf-add paths invoke a best-effort backup. Worker spawn strips Cursor seatbelt env.

**Tech Stack:** bash, Colima, Docker Compose, pg_dump/pg_restore, Alembic, pytest, existing `ops.refresh_job` / `collection_shelf` hooks.

## Global Constraints

- Never accept an empty `auction_warehouse` as a successful start-local outcome.
- Retention: keep only the newest `output/backups/auction-warehouse-*` folder after a successful backup.
- Backup failures must not fail refresh/import UX (log only).
- Dump artifacts must include `.dump`, `.sql.gz`, extensions/pg_settings/schemas/table-counts/indexes TSVs + manifest.
- Do not start the compose `collector` service from start-local; DB only.
- Strip `CURSOR_SANDBOX` / seatbelt cache env when spawning the local refresh worker.
- Workstream A only — no purchase ingest / Record City / Discogs work in this plan.

## File map

| File | Responsibility |
|---|---|
| `auction_etl/services/local_warehouse_backup.py` | Latest dump picker, prune, debounce, best-effort backup runner |
| `tests/test_local_warehouse_backup.py` | Unit tests for picker/prune/debounce/sandbox strip helpers |
| `scripts/backup-auction-warehouse.sh` | RP-style dump + indexes.tsv + validation + prune call |
| `infra/db/local-warehouse-tuning.sql` | Idempotent ANALYZE (+ optional IF NOT EXISTS safety) |
| `scripts/enforce-local-warehouse-tuning.sh` | Apply tuning SQL + log key GUCs |
| `scripts/start-local.sh` | Colima/compose create + empty-volume restore ladder |
| `auction_etl/services/local_refresh_dispatch.py` | Strip sandbox env on worker spawn |
| `auction_etl/services/refresh_jobs.py` | Hook backup on `mark_refresh_job_completed` |
| `auction_etl/services/collection_shelf.py` | Debounced backup on new owned_copy create |
| `docs/RUNBOOK.md`, `README.md` | Wipe recovery + backup triggers |

---

### Task 1: Backup helper library (picker, prune, debounce)

**Files:**
- Create: `auction_etl/services/local_warehouse_backup.py`
- Test: `tests/test_local_warehouse_backup.py`

**Interfaces:**
- Produces:
  - `BACKUP_DIR_PREFIX = "auction-warehouse-"`
  - `DUMP_BASENAME = "5544-auction_warehouse.dump"`
  - `list_backup_dirs(base: Path) -> list[Path]`
  - `latest_backup_dir(base: Path) -> Path | None`
  - `latest_dump_path(base: Path) -> Path | None`
  - `prune_old_backups(base: Path, *, keep: Path | None = None) -> list[Path]` — deletes all other `auction-warehouse-*` dirs; returns removed paths
  - `warehouse_looks_empty(engine_or_url) -> bool` — true when `warehouse.auction` missing or unreadable
  - `should_run_debounced_backup(now: float, last_started_at: float | None, debounce_seconds: float = 60.0) -> bool`
  - `sandbox_env_keys_to_strip() -> frozenset[str]`
  - `scrub_worker_environment(env: Mapping[str, str]) -> dict[str, str]`
  - `run_warehouse_backup_best_effort(*, repo_root: Path, reason: str) -> bool`

- [ ] **Step 1: Write failing tests** for latest picker (timestamp dirname order), prune keeps newest only, debounce window, scrub removes `CURSOR_SANDBOX` and known cache keys.

- [ ] **Step 2: Run pytest** on `tests/test_local_warehouse_backup.py` — expect fail (module missing).

- [ ] **Step 3: Implement** `local_warehouse_backup.py` with those functions. `run_warehouse_backup_best_effort` shells out to `scripts/backup-auction-warehouse.sh` and then prune; catches exceptions, logs, returns False on failure.

- [ ] **Step 4: Run pytest** — expect pass.

- [ ] **Step 5: Commit** `feat: add local warehouse backup helper (latest/prune/debounce/sandbox scrub)`

---

### Task 2: Backup script — indexes.tsv + prune after success

**Files:**
- Modify: `scripts/backup-auction-warehouse.sh`
- Test: extend `tests/test_local_warehouse_backup.py` with a subprocess dry check only if cheap; otherwise assert script source contains indexes query + prune invocation.

- [ ] **Step 1: Write failing test** that `backup-auction-warehouse.sh` source mentions `pg_indexes` / `indexes.tsv` and calls prune helper or embeds newest-only prune.

- [ ] **Step 2: Implement** indexes TSV dump:

```sql
SELECT schemaname || E'\t' || indexname || E'\t' || tablename || E'\t' || indexdef
FROM pg_indexes
WHERE schemaname NOT IN ('pg_catalog', 'information_schema')
ORDER BY 1, 2;
```

Add to required validation list. After successful validation, prune older backup dirs (keep `$OUTDIR` only) via Python helper:

```bash
"$REPO_ROOT/.venv/bin/python" -c "from pathlib import Path; from auction_etl.services.local_warehouse_backup import prune_old_backups; prune_old_backups(Path(r'$BACKUP_BASE'), keep=Path(r'$OUTDIR'))"
```

- [ ] **Step 3: Run** unit/source tests; optionally run a real backup against live `:5544` if up and confirm `indexes.tsv` exists and only one folder remains under `output/backups/`.

- [ ] **Step 4: Commit** `feat: capture warehouse indexes in backup and keep newest dump only`

---

### Task 3: Post-restore tuning enforce

**Files:**
- Create: `infra/db/local-warehouse-tuning.sql`
- Create: `scripts/enforce-local-warehouse-tuning.sh`

**Interfaces:**
- Consumes: `DATABASE_URL` or `PGHOST/PGPORT/PGUSER/PGPASSWORD/PGDATABASE` defaults for 5544/auction
- Produces: exit 0 after ANALYZE of hot tables; prints key GUCs

- [ ] **Step 1: Write** `infra/db/local-warehouse-tuning.sql` with `ANALYZE` for:
  `warehouse.auction`, `warehouse.auction_detail`, `warehouse.owned_copy`, `warehouse.collection_bill`, `ops.refresh_job`, `ops.refresh_marketplace`  
  (use `DO $$ ... $$` or plain ANALYZE; ignore missing-relation errors via PL/pgSQL EXCEPTION blocks so empty mid-restore doesn’t hard-crash if called early — but start-local calls this only after restore+alembic).

- [ ] **Step 2: Write** `scripts/enforce-local-warehouse-tuning.sh` that applies the SQL and logs GUCs (`shared_buffers`, `work_mem`, `maintenance_work_mem`, `effective_cache_size`, `random_page_cost`).

- [ ] **Step 3: Smoke** against live DB if up: `./scripts/enforce-local-warehouse-tuning.sh`.

- [ ] **Step 4: Commit** `feat: add local warehouse post-restore ANALYZE tuning script`

---

### Task 4: start-local recreate + restore-from-latest

**Files:**
- Modify: `scripts/start-local.sh`
- Test: `tests/test_start_local_recoverability.py` — source contract tests (compose up db, restore, alembic, enforce, never empty messaging)

- [ ] **Step 1: Write failing source tests** asserting start-local mentions: `colima start`, `compose` + `up -d db`, `latest_dump`/`pg_restore`, `alembic upgrade head`, `enforce-local-warehouse-tuning`, and fails when no dump.

- [ ] **Step 2: Implement ensure ladder** per spec:
  - load `.env.auction-etl.private` when present for COLIMA_* / AUCTION_DB_PORT
  - create Colima with cpu/mem/disk
  - `compose up -d db` when container missing
  - detect empty warehouse (`warehouse.auction` missing)
  - restore latest dump or fail
  - alembic + enforce tuning

- [ ] **Step 3: Run source tests**.

- [ ] **Step 4: Commit** `feat: start-local recreates Colima DB and restores latest warehouse dump`

---

### Task 5: Trigger hooks + worker sandbox strip

**Files:**
- Modify: `auction_etl/services/local_refresh_dispatch.py`
- Modify: `auction_etl/services/refresh_jobs.py` (`mark_refresh_job_completed`)
- Modify: `auction_etl/services/collection_shelf.py` (`save_owned_copy` / create path)
- Test: `tests/test_local_warehouse_backup.py` (scrub already covered); add hook presence source tests; optional monkeypatch unit for completed → backup called.

- [ ] **Step 1: Write failing tests** that worker env scrub is applied in `ensure_local_refresh_worker`, and that `mark_refresh_job_completed` / shelf create call `run_warehouse_backup_best_effort`.

- [ ] **Step 2: Implement** sandbox scrub in dispatch; call best-effort backup after successful complete; debounced backup when `save_owned_copy` inserts a new row (not every billing field save — only create / first insert).

- [ ] **Step 3: Run tests**.

- [ ] **Step 4: Commit** `feat: backup warehouse after refresh/shelf-add; scrub worker sandbox env`

---

### Task 6: Docs + live smoke

**Files:**
- Modify: `docs/RUNBOOK.md`
- Modify: `README.md` (backup / start-local sections)

- [ ] **Step 1: Document** wipe recovery, newest-only retention, backup triggers, tuning enforce.

- [ ] **Step 2: Live smoke** (if Colima up): run backup script; confirm indexes.tsv; run enforce script; confirm start-local no-op when DB healthy.

- [ ] **Step 3: Commit** `docs: local recoverability runbook and start-local restore path`

---

## Execution handoff

After plan commit, implement Tasks 1→6 in order with TDD. Then return to workstream B design.
