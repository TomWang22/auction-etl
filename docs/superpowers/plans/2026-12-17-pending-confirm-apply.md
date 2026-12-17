# Apply pending (blanks-only) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make Pending confirm a safe inspect→apply loop: fill blanks on matched acquisitions, land ready/new rows, dismiss junk — never overwrite set fields, no per-row questions.

**Architecture:** Extend `land_ready_pending` into an apply pass that (1) matches existing copies including incomplete catalog stubs, (2) writes blanks-only via a dedicated fill helper, (3) lands ready/new_copy as today, (4) dismisses `left_out`. React renames the button and clarifies copy. Route stays `POST .../land-ready` for compatibility.

**Tech Stack:** Python (collection_api / collection_shelf), pytest, React CollectionPage.

## Global Constraints

- Blanks only — never overwrite paid/delivered/price/currency/seller/existing cost lines.
- No per-row fill/overwrite prompts.
- Ingest still only enqueues; apply is user-triggered.
- React dual-run surface; no Streamlit rewrite required.

---

### Task 1: Blanks-only fill helper + tests

**Files:**
- Modify: `auction_etl/services/collection_shelf.py` (new helper near `fill_owned_purchase_facts` / `save_billing_note`)
- Test: `tests/test_purchase_sync_apply.py` or new `tests/test_pending_apply.py`

**Interfaces:**
- Produces: `fill_purchase_blanks_only(engine, *, account_id, user_id, purchase, marketplace, listing_id) -> int` — COALESCE dates/price/currency/seller; merge missing cost lines into notes.

- [ ] **Step 1:** Failing tests — existing price kept; empty delivered filled; note gains Shipping without replacing Tax; placeholder seller `log` replaced.
- [ ] **Step 2:** Implement helper (do not use `line_price_replaces_shelf` overwrite).
- [ ] **Step 3:** Tests pass.

### Task 2: Catalog↔incomplete stub match in classify / apply

**Files:**
- Modify: `auction_etl/services/collection_shelf.py` (`_classify_one` or apply-time matcher)
- Modify: `auction_etl/services/collection_api.py` (`land_ready_pending`)
- Test: `tests/test_pending_apply.py`

**Interfaces:**
- Consumes: `fill_purchase_blanks_only`
- Produces: apply pass treats catalog match to incomplete purchased stub as fill target; ambiguous multi-stub → leave pending

- [ ] **Step 1:** Failing test — eBay pending with catno fills incomplete discogs/log stub, clears pending.
- [ ] **Step 2:** Wire match + blanks fill in `land_ready_pending`; dismiss `left_out`.
- [ ] **Step 3:** Tests pass; ready/new_copy landing still works.

### Task 3: React Apply pending UX

**Files:**
- Modify: `web/src/pages/CollectionPage.tsx`
- Rebuild: `web/dist`

- [ ] **Step 1:** Rename button to **Apply pending**; update helper/tooltip/toast copy.
- [ ] **Step 2:** `npm run build`.

### Task 4: Verify

- [ ] Run focused pytest module(s).
- [ ] Smoke: pending with ready rows + one incomplete stub path if fixtures allow.
