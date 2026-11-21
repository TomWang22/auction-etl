# Headed Purchase Ingest Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Headed Buyee package-PDF + eBay purchase-history ingest into the existing My collection confirm queue, with leave-out / dismiss so over-ingest is deletable.

**Architecture:** Pure parsers discover package ids and pdfoutput URLs from mybaggages HTML; a headed fetcher downloads PDFs via the Buyee owner profile; bytes feed existing Buyee PDF readers. eBay walks purchase history similarly. Session queue reuses `hold_import_purchases` + Leave out; durable dismiss/watermark state is account-scoped JSON under `~/.auction-etl/runtime/purchase-ingest/`.

**Tech Stack:** Playwright headed profiles, pypdf/existing Buyee PDF path, Streamlit My collection, pytest.

## Global Constraints

- No silent shelf writes; confirm queue only.
- Reuse existing Buyee multi-item PDF bill allocation (Oct 2026 specs).
- Package PDF URL shape: `https://buyee.jp/mybaggages/pdfoutput/{K…}?lang=default`.
- Skip not-yet-shipped packages (no Date shipped / no international tracking).
- Leave out per row + leave out all pending + dismiss package/order required.
- Workstream B only (not Record City C / Discogs D).

## File map

| File | Responsibility |
|---|---|
| `auction_etl/services/purchase_ingest_discovery.py` | Parse mybaggages HTML → package records; pdfoutput URL builder; eBay purchase list helpers |
| `auction_etl/services/purchase_ingest_state.py` | Watermarks + dismissed package/order ids (load/save) |
| `auction_etl/services/purchase_ingest_buyee.py` | Headed list+download orchestration |
| `auction_etl/services/purchase_ingest_ebay.py` | Headed purchase history orchestration |
| `tests/test_purchase_ingest_discovery.py` | Fixture HTML → ids/URLs/eligibility |
| `tests/test_purchase_ingest_state.py` | Dismiss / watermark |
| `app/pages/17_My_Collection.py` | Headed import button, Leave out all, dismiss wiring |
| `docs/RUNBOOK.md` | Operator steps |

---

### Task 1: Discovery parsers (Buyee packages)

**Files:**
- Create: `auction_etl/services/purchase_ingest_discovery.py`
- Create: `tests/fixtures/buyee_mybaggages_sample.html` (minimal synthetic)
- Test: `tests/test_purchase_ingest_discovery.py`

**Interfaces:**
- `BuyeePackageRef(package_id, shipped_on, tracking_number, item_count, pdf_url, billable: bool)`
- `buyee_pdfoutput_url(package_id: str) -> str`
- `parse_buyee_mybaggages_html(html: str) -> tuple[BuyeePackageRef, ...]`
- `billable` true when shipped_on or tracking_number present

- [ ] **Step 1: Write failing tests** for URL builder + HTML with two packages (one billable multi-item, one not shipped).
- [ ] **Step 2: Implement** discovery module.
- [ ] **Step 3: Pass tests; commit.**

---

### Task 2: Dismiss / watermark state + leave-out-all helper

**Files:**
- Create: `auction_etl/services/purchase_ingest_state.py`
- Test: `tests/test_purchase_ingest_state.py`
- Modify: `app/pages/17_My_Collection.py` (Leave out all pending button)

**Interfaces:**
- `load_purchase_ingest_state(account_id) -> PurchaseIngestState`
- `save_purchase_ingest_state(account_id, state)`
- `dismiss_package(state, package_id) -> state`
- `undismiss_package(state, package_id) -> state`
- `is_dismissed(state, package_id) -> bool`

- [ ] **Step 1: Failing tests** for dismiss round-trip.
- [ ] **Step 2: Implement** JSON under `~/.auction-etl/runtime/purchase-ingest/{account_id}.json`.
- [ ] **Step 3: UI** “Leave out all pending” calling `_remove_pending_purchases` for every pending id.
- [ ] **Step 4: Commit.**

---

### Task 3: Headed Buyee package fetch → import queue

**Files:**
- Create: `auction_etl/services/purchase_ingest_buyee.py`
- Test: unit with mocked page HTML/PDF bytes feeding `parse_purchase_pages` / existing PDF reader
- Modify: `17_My_Collection.py` — button “Import Buyee packages (headed)”

- [ ] **Step 1: Implement** list page navigate → parse → filter billable & not dismissed → download each pdfoutput → parse PDFs → merge into `collection-import-pending`.
- [ ] **Step 2: On dismiss from UI for a package id, persist dismiss.**
- [ ] **Step 3: Tests + commit.**

---

### Task 4: Headed eBay purchase history

**Files:**
- Create: `auction_etl/services/purchase_ingest_ebay.py`
- Modify: My collection button
- Test: discovery fixture for purchase list HTML if available; otherwise source contract + mock

- [ ] Walk `/mye/myebay/purchase`, open order details when needed, parse into pending queue; leave-out/dismiss order ids.
- [ ] Commit.

---

### Task 5: RUNBOOK + smoke notes

- Document Buyee package PDF URL, headed buttons, Leave out / Leave out all / dismiss.
- Commit.

---

## Execution

Implement Tasks 1→5 in order with TDD. Prefer Buyee packages before eBay.
