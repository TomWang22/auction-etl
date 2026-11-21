# Signed-in backfill fold-in Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Against the signed-in local account, backfill marketplace sales since the 2026-10-06 restore cutoff through now, ingest Buyee/eBay purchase history, paste the three Record City JP invoices, then run same-catalog/same-title Discogs fill so missing matrix/catalog catches up without weak auto-assign.

**Architecture:** Local authority DB (`127.0.0.1:5544`) already restored from the Oct 6 dump. Fold-in is operator-driven through Streamlit (My Collection + Refresh) using the headed sessions already exported for eBay/Buyee, plus Record City paste fixtures. No new marketplace scraper for Record City — the three invoices are the source of truth for those line ids.

**Tech Stack:** Streamlit My Collection, local refresh worker, headed CDP sessions, `parse_purchase_export` / Record City paste, `fill_same_catalog_identities` (+ same-title inheritance).

## Global Constraints

- Never wipe or empty the local warehouse; restore/backup ladder stays as-is.
- Discogs: unique catalog or operator pick only for *new* searches; sibling fill reuses accepted `pressing_id` only.
- Leave out / dismiss over-ingested Buyee packages and eBay orders — do not invent shelf rows.
- Record City shipping splits across line items by weight/share rules already in `collection_import`; verify totals match invoice shipping.
- Account context = whatever account is signed into Streamlit for this fold-in.

---

## File map

| Path | Role |
|------|------|
| `tests/fixtures/recordcity/order_*.txt` | Exact three JP invoices for regression + paste source |
| `tests/test_recordcity_live_invoices.py` | Line-count / shipping / order-date assertions |
| `app/pages/17_My_Collection.py` | Paste + headed Buyee/eBay + Fill same catalogs & titles |
| `docs/ENGINEERING.md` / `README.md` | Point at this fold-in checklist if needed |

---

### Task 1: Fixture regression for the three Record City invoices

**Files:**
- Create: `tests/fixtures/recordcity/order_1625636053.txt` (2 LPs, ship 2808)
- Create: `tests/fixtures/recordcity/order_1695240418.txt` (50 LPs, ship 23750)
- Create: `tests/fixtures/recordcity/order_7880614.txt` (60 lines LP+7", ship 10416)
- Create: `tests/test_recordcity_live_invoices.py`

- [ ] **Step 1: Write the failing/live parser test**

```python
from pathlib import Path
from decimal import Decimal
from auction_etl.services.collection_import import parse_purchase_export, copy_costs

FIXTURES = Path(__file__).parent / "fixtures" / "recordcity"

def test_order_1625636053_two_teresa_lps():
    parsed = parse_purchase_export((FIXTURES / "order_1625636053.txt").read_text())
    assert len(parsed.purchases) == 2
    assert {r.external_id for r in parsed.purchases} == {"3224142", "3390905"}
    ships = [copy_costs(r.billing_note)["shipping"] for r in parsed.purchases]
    assert sum(ships, Decimal("0")) == Decimal("2808")

# similarly 50 lines / 23750 and 60 lines / 10416 with order dates
```

- [ ] **Step 2: Run test; fix parser only if a real invoice line is dropped**

Run: `.venv/bin/python -m pytest tests/test_recordcity_live_invoices.py -q`

- [ ] **Step 3: Commit fixtures + test**

```bash
git add tests/fixtures/recordcity tests/test_recordcity_live_invoices.py
git commit -m "Lock Record City JP invoices used for signed-in fold-in."
```

---

### Task 2: Preflight local stack + signed-in account

- [ ] **Step 1: Confirm Postgres on :5544 and Streamlit/worker unsandboxed**

```bash
pg_isready -h 127.0.0.1 -p 5544
# Streamlit + refresh worker must NOT inherit CURSOR_SANDBOX=seatbelt
```

- [ ] **Step 2: Confirm Streamlit shows the intended account** (the one that owns the shelf / Buyee / eBay sessions). Note `account_id` from UI or env — all headed ingest and fills bind to that account.

- [ ] **Step 3: Snapshot before fold-in** (optional but preferred)

```bash
./scripts/backup-auction-warehouse.sh
```

---

### Task 3: Marketplace sales gap (2026-10-06 → now)

- [ ] **Step 1: Queue Refresh for the five marketplaces** (or the subset the account tracks) with sold/search windows covering **2026-10-06 through today**.

- [ ] **Step 2: Watch the refresh worker** until jobs finish; confirm no PermissionError on `~/.auction-etl` and that Yahoo is included if it was missing earlier.

- [ ] **Step 3: Spot-check** a known sold Teresa/Momoe listing after 10/6 appears in collector/shelf views.

---

### Task 4: Purchase history (Buyee + eBay)

- [ ] **Step 1: My Collection → Import Buyee packages (headed)** — Package Information PDFs from mybaggages; **Leave out** / **Leave out all pending** anything not yours; dismiss sticks for later runs.

- [ ] **Step 2: My Collection → Import eBay purchases (headed)** — purchase history since 10/6 (and earlier gaps if the account still needs them); dismiss junk orders.

- [ ] **Step 3: Confirm queue** — each kept row attaches yen/shipping to the matching owned copy; no duplicate phantom copies.

---

### Task 5: Record City three invoices

- [ ] **Step 1: Paste** `order_1625636053.txt`, then `1695240418`, then `7880614` into My Collection bill paste (or one combined paste if the parser keeps order boundaries). Prefer one order per paste if multi-order paste is ambiguous.

- [ ] **Step 2: Confirm counts** — 2 + 50 + 60 = **112** confirm rows; shipping sums 2808 / 23750 / 10416 respectively.

- [ ] **Step 3: Accept onto shelf** for the signed-in account; verify line ids (e.g. `3211316`, `3562388`) land as `recordcity` owned copies with item price + split shipping.

---

### Task 6: Discogs fill (catalog + same-title matrix)

- [ ] **Step 1: On My Collection shelf, click Fill same catalogs & titles** — leftover unique catalogs may search Discogs once; same-title siblings inherit `pressing_id` / catalog / matrix without another call.

- [ ] **Step 2: Manual pick** any remaining ties (promo vs stock, dual pressings). Do not force title-only auto-assign.

- [ ] **Step 3: Spot-check** Shunkinsho / dual Akai Giawaku / promo Hit Zenkyokusyu: same catalog siblings share matrix; different pressings stay distinct.

---

### Task 7: Post-fold-in backup + docs touch

- [ ] **Step 1: Backup after successful fold-in** (refresh hook may already do this; run script if not).

- [ ] **Step 2: Note results** in chat (counts filled, leftovers needing pick). Commit only code/fixture changes — not DB dumps.

---

## Acceptance

- Parser tests green for all three fixture invoices.
- Signed-in account has Record City 112 lines with correct shipping splits.
- Sales gap since 10/6 refreshed for tracked marketplaces.
- Buyee/eBay purchase history ingested with leave-out/dismiss used where needed.
- Same-title/catalog fill reused Discogs matrix on siblings; no weak title-only assigns.
