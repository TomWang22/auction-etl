# One-click purchase sync Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** One **Sync purchases** action that background-fetches Buyee/eBay history, auto-shelves clear matches, and leaves only leftovers for a short review.

**Architecture:** Reuse headed fetchers + `classify_purchases` / `save_owned_copy`. Add a pure sync decision layer (`auto_shelf` | `review` | `skip`), an apply path that writes shelf/bills without Streamlit, then a Postgres job + local worker and Sync UI (progress, review, Reconnect).

**Tech Stack:** Python, SQLAlchemy/Postgres (`ops` job pattern), Streamlit My Collection, Playwright headed fetchers, existing `collection_shelf` / `collection_import`.

## Global Constraints

- Auto-shelf only clear matches (tracked artist or known listing); leftovers → review; chrome/non-music → skip.
- No Discogs required on auto path (v1).
- Dry-run off by default.
- Headed fetchers remain the engine; Sync is the client CTA.
- Idempotent on external ids / package ids / already-owned.

---

### Task 1: Sync decision classifier (pure)

**Files:**
- Create: `auction_etl/services/purchase_sync_classify.py`
- Test: `tests/test_purchase_sync_classify.py`

**Interfaces:**
- Consumes: `ImportMatch` from `collection_shelf`; `listing_belongs_to_tracked_artists`; `listing_title_is_chrome` / music checks already reflected in ImportMatch statuses
- Produces: `SyncOutcome = Literal["auto_shelf", "review", "skip"]`; `SyncDecision`; `decide_sync_outcome(match, *, tracked_names) -> SyncDecision`; `partition_sync_decisions(...)`

- [ ] **Step 1: Write failing tests** for ready→auto, new_copy+tracked→auto, new_copy+unknown→review, left_out/already→skip, pick→review, backfill→auto_shelf
- [ ] **Step 2: Run tests — expect fail**
- [ ] **Step 3: Implement classifier**
- [ ] **Step 4: Run tests — expect pass**
- [ ] **Step 5: Commit**

---

### Task 2: Apply auto-shelf + durable review leftovers

**Files:**
- Create: `auction_etl/services/purchase_sync_apply.py`
- Modify: `auction_etl/services/purchase_ingest_queue.py` (review leftovers reuse or sibling file)
- Test: `tests/test_purchase_sync_apply.py`

**Interfaces:**
- Consumes: `decide_sync_outcome`, `save_owned_copy`, `mark_listing_purchased`, `save_package_bill` / billing note helpers
- Produces: `apply_purchase_sync(engine, account_id, user_id, purchases, *, tracked_names, owned_external_ids?) -> PurchaseSyncApplyResult` with shelved / review / skipped counts and leftover `ParsedPurchase` list

- [ ] **Step 1: Failing tests** with mocked engine/save or lightweight fakes
- [ ] **Step 2: Implement apply** (ready→mark_listing_purchased; new_copy→save_owned_copy; backfill→bill only; review→queue)
- [ ] **Step 3: Persist leftovers** via pending queue API
- [ ] **Step 4: Tests green + commit**

---

### Task 3: Prove on pending Buyee + Sync CTA (UI thin)

**Files:**
- Modify: `app/pages/17_My_Collection.py`
- Optional script: `scripts/apply_pending_purchase_sync.py`

**Interfaces:**
- Button **Sync purchases** (v1 may run apply on durable pending + kick headed fetch when worker not ready yet — prefer apply-first so 65 Buyee rows land)
- Show counts: shelved / need review / skipped
- Review list: Add all / Skip all using existing leave-out patterns

- [ ] **Step 1: CLI/script apply pending for account → shelf**
- [ ] **Step 2: Wire Sync purchases** to apply pending + caption progress
- [ ] **Step 3: Manual smoke: refresh My collection, Collected increases**
- [ ] **Step 4: Commit**

---

### Task 4: purchase_sync_job + local worker

**Files:**
- Create: migration / `ops.purchase_sync_job` (or JSON runtime if mirroring refresh is too heavy — prefer Postgres like refresh)
- Create: `auction_etl/services/purchase_sync_jobs.py`
- Create: `scripts/run_purchase_sync_worker.py`
- Modify: My Collection Sync to enqueue like `enqueue_refresh_via_local_worker`

- [ ] **Step 1: Job create/load/update helpers + tests**
- [ ] **Step 2: Worker runs Buyee then eBay fetchers → apply_purchase_sync**
- [ ] **Step 3: UI polls job progress**
- [ ] **Step 4: Commit**

---

### Task 5: Reconnect + watermarks polish + RUNBOOK

**Files:**
- Modify: Sync UI for `auth_required` + Reconnect
- Modify: `docs/RUNBOOK.md`, README My collection blurb

- [ ] **Step 1: Surface auth_required per channel**
- [ ] **Step 2: Reconnect launches existing export/owner path then resume**
- [ ] **Step 3: RUNBOOK + commit**

---

## Execution note

Ship Task 1→3 first so existing Buyee pending (65) becomes Collected without waiting on the full worker. Task 4–5 complete the one-click product.
