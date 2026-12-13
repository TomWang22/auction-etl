# Signed-in backfill fold-in Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Against the signed-in local account: (1) refresh marketplace sales **2026-10-06 → today**, (2) ingest purchase history into **My Collection** (eBay headed + Buyee Package Information PDFs + Record City JP invoices + manual add for off-platform), (3) only then run Discogs hybrid fill (**approach C**) as a post-ingest extension. Bulk-lot delivery dates: editing one copy in an order applies to the whole order.

**Architecture:** Local authority DB (`127.0.0.1:5544`) already restored from the Oct 6 dump. Fold-in is operator-driven through Streamlit **My Collection** (and Refresh for sales) using headed sessions for eBay/Buyee, plus Record City paste fixtures. The in-page list of owned copies is the **collection view** (internally `collection_shelf` / “shelf” in code) — user-facing copy must say **My Collection**, not a separate “shelf app.” No new marketplace scraper for Record City — the three invoices are the source of truth for those line ids. Facebook / private sales stay **manual add** forever; automation never replaces that path.

**Tech Stack:** Streamlit My Collection, local refresh worker, headed CDP sessions (Buyee Package Information PDFs + eBay purchase history), `parse_purchase_export` / Record City paste, manual intake, `fill_same_catalog_identities` (+ same-title inheritance), Discogs API.

## Global Constraints

- Never wipe or empty the local warehouse; restore/backup ladder stays as-is.
- **User language:** say **My Collection** in UI/docs; “shelf” is internal code only.
- **Manual add stays first-class** — Facebook, private deals, anything missing from Buyee/eBay/Record City official history must still be addable by hand. Automatic ingest only covers transactions that exist in those official channels.
- **Buyee path:** headed walk of Package Information → discover package/order keys → fetch each `pdfoutput/{K…}` PDF automatically (scrape-style), then parse into the confirm queue. Leave out / dismiss still apply.
- **eBay path:** headed purchase-history walk (**all pages**, not a 2-page cap) → open each **View order details** card for item/shipping/tax/order total (multi-item orders share one ship rate) → confirm queue; dismiss junk.
- **Buyee path:** Delivery list at `https://buyee.jp/mybaggages/shipped/{n}` → **Download as PDF** / `pdfoutput/{K…}` per package → existing PDF bill parser. File-drop screenshots remain the manual fallback.
- **Discogs purchases (later, same shape as eBay):** signed-in `https://www.discogs.com/sell/purchases` → each order `https://www.discogs.com/sell/order/{id}` for item/shipping/tax/total breakdown. Not in this fold-in’s live path yet; `_discogs_rows` already parses order-detail text when pasted.
- **Discogs = approach C (hybrid), after purchases** — not interleaved with refresh/ingest. One search per leftover unique catalog; auto-assign only when catalog locks a single release; same-catalog + same-title siblings inherit accepted `pressing_id` (matrix from API); ties / promo-vs-stock / title-only → operator pick. Never title-only auto-assign.
- **Bulk-lot delivery:** Save delivered-on (and order paid-on) on **any one** copy stamps **all** sibling copies from that purchase lot by default. `order_id` is only an internal join key to find those siblings — not a My Collection column the operator cares about. What matters is filling the real collection fields (`paid_on`, `delivered_on`, item yen, shipping/fees, catalog, etc.) on every owned copy. Opt-out only via explicit “selected copies only.”
- **Live order of work (locked):** (1) refresh marketplace sales 10/6→today, (2) purchase history into My Collection, (3) Discogs C to restore identity lost since the restore.
- Leave out / dismiss over-ingested Buyee packages and eBay orders — do not invent collection rows.
- Record City shipping splits across line items; verify totals match invoice shipping.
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

### Task 4: Purchase history (Buyee Package Information + eBay) — automatic where official

- [ ] **Step 1: My Collection → Import Buyee packages (headed)** — open Package Information / Delivery, discover each package/order key, **automatically fetch** `pdfoutput/{K…}` PDFs (scrape-style), parse into the confirm queue. **Leave out** / **Leave out all pending** anything not yours; dismiss sticks for later runs.

- [ ] **Step 2: My Collection → Import eBay purchases (headed)** — purchase history since 10/6 (and earlier gaps if needed); dismiss junk orders.

- [ ] **Step 3: Confirm queue** — each kept row attaches yen/shipping into **My Collection**; no duplicate phantom copies.

- [ ] **Step 4: Manual add still available** — for Facebook / private / anything not in Buyee·eBay·Record City history, use the existing manual / lot intake on My Collection. Automation must not hide or remove that path.

---

### Task 5: Record City three invoices

- [ ] **Step 1: Paste** `order_1625636053.txt`, then `1695240418`, then `7880614` into My Collection bill paste (one order per paste if multi-order paste is ambiguous).

- [ ] **Step 2: Confirm counts** — 2 + 50 + 60 = **112** confirm rows; shipping sums 2808 / 23750 / 10416 respectively.

- [ ] **Step 3: Accept into My Collection** for the signed-in account; verify line ids (e.g. `3211316`, `3562388`) land as `recordcity` owned copies with item price + split shipping.

---

### Task 6: Discogs fill (decide approach before the live pass)

**Why this is the hard part:** ~112 Record City lines share many catalogs (including promo vs stock and two physical copies of the same catalog). Same-title inheritance speeds matrix fill only when one accepted Discogs pressing already exists. Facebook/manual copies may have weak or no catalog. Discogs rate limits punish “search every row.”

**Approaches (pick one before running live fill):**

| | Approach | Behavior | Trade-off |
|---|----------|----------|-----------|
| **A** | Aggressive auto | Search Discogs for every unique folded catalog on the collection; auto-assign unique hits; inherit same-title/catalog siblings | Fastest completeness; risk of wrong promo/stock lock if “unique” is too loose |
| **B** | Operator-every-hit | Never auto-assign from search; operator picks every Discogs shortlist; siblings may still inherit after a pick | Safest; slow on 50+ unique catalogs |
| **C (recommended)** | Hybrid evidence | One search per leftover unique catalog; auto-assign **only** when catalog locks a single release; same-catalog + same-title siblings inherit that accepted `pressing_id` (matrix from API); ties / promo-vs-stock / title-only → operator pick; manual/Facebook copies join the same rules once a catalog or donor pressing exists | Matches Design D; balances speed and evidence |

- [ ] **Step 0: User approves A / B / C** (or a variant) — write short note into `docs/superpowers/specs/2026-11-21-discogs-title-match-design.md` or a fold-in addendum before clicking fill.

- [ ] **Step 1: My Collection → Fill same catalogs & titles** under the chosen approach.

- [ ] **Step 2: Manual pick** remaining ties (promo vs stock, dual pressings, Facebook rows without catalog).

- [ ] **Step 3: Spot-check** Shunkinsho / dual Akai Giawaku / promo Hit Zenkyokusyu / same-title empty-catalog siblings: shared matrix only when pressing is the same; different pressings stay distinct.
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
