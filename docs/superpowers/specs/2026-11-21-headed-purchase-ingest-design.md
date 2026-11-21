# Headed purchase ingest (eBay + Buyee packages)

**Date:** 2026-11-21  
**Status:** Approved direction (workstream B)  
**Depends on:** existing `collection_import` / Buyee PDF billing (`2026-10-11-buyee-pdf-billing-design.md`, `2026-10-11-collection-bill-and-record-panels-design.md`)  
**Out of scope:** Record City bulk split (C), Discogs title robustness (D), marketplace *sales* refresh

## Problem

My collection billing (shipping / tax / fees) stays empty until the collector drops order text or a Buyee invoice PDF. That does not scale:

- eBay purchase history is long (`/mye/myebay/purchase`); order details hold the breakdown.
- Buyee bills live under **Package Information / Delivery**, not a single “won” list. Example package PDF:  
  `https://buyee.jp/mybaggages/pdfoutput/K2605299391?lang=default`  
  One package can ship **multiple** auctions (screenshot: `K2605299391` = two Teresa Teng LPs). Parsing for that already exists; **discovery + download of every package PDF** does not.

File drop remains useful for one-offs; it must not be the main path for a heavy buyer.

## Goal

A headed owner session can pull **all eligible** purchase/order/package documents into the existing confirm → bill-match pipeline, respecting shipment/delivery state, without silent shelf writes.

## Non-goals

- Changing how multi-copy Buyee package charges allocate (already specified Oct 2026).
- OCR of screenshots.
- Auto-confirming onto the shelf without the collector’s confirm step.
- Replacing Yahoo JP / eBay *sold* refresh.

## What already works (reuse)

| Capability | Location |
|---|---|
| Buyee invoice PDF → charge lines | `collection_import` + buyee PDF billing specs |
| Multi-auction package: per-copy fees + package shipping/customs | collection-bill panels spec |
| Match bill → shelf by listing id (`JDirectItems Auction(m…)`, eBay item #) | same |
| eBay / Buyee / Record City HTML drop parse | `ParsedPurchase` / Bring in purchases |
| Buyee headed profile | existing `buyee` browser profile / CDP patterns |

## Architecture

```text
My collection → "Import purchases" (headed)
  ├─ eBay owner profile
  │    walk /mye/myebay/purchase (paginate)
  │    for each order needing breakdown → open order details
  │    emit HTML/text → existing ebay parsers → confirm queue
  └─ Buyee owner profile
       walk Package Information / Delivery (mybaggages list)
       for each eligible package K… → GET/download pdfoutput/K…?lang=default
       emit PDF bytes → existing Buyee PDF reader → confirm / bill preview
            (N auctions in one PDF → N matched shelf rows + package lines)

File/PDF drop = fallback only (unchanged parsers)
```

## Buyee package path (critical)

### List surface

Operator-facing: Buyee **Package Information** (and Delivery filters as exposed in UI). Mechanically: the logged-in mybaggages list that shows:

- Package number (`K…`)
- Date shipped
- International shipping number
- List of items (shop, order number `R…`, item name, qty)
- Actions including **Download as PDF** → ` /mybaggages/pdfoutput/{packageId}?lang=default`

### Eligibility / respect shipped & delivery

Only ingest packages that are in a **billable shipped** state (international shipping number present and/or Date shipped set). Skip or park:

- Not yet packaged / waiting warehouse consolidation
- Cancelled / refunded packages
- Already-ingested package ids (idempotent by `K…` + content hash)

“Delivery” status on the shelf (`in_process` | `delivered`) stays informational per Oct billing spec — do **not** block bill attach on later Buyee logistics stages. Prefer setting `delivered_on` / fulfillment hint from **Date shipped** or tracking when the PDF/list provides it, without overwriting a collector-confirmed delivered date.

### Multi-item shipments

One PDF for `K2605299391` with two `JDirectItems Auction(…)` rows must:

1. Parse both auctions + shared international shipping / customs as today.
2. Preview **both** shelf matches before save.
3. Never invent a single merged shelf copy for two auctions.

### Rate / politeness

Same family as marketplace refresh: headed, human-paced delays, reuse Buyee storage/profile, no parallel PDF hammering. Stop cleanly on WAF / sign-in required and surface `authentication_required` style messaging in the UI.

## eBay path

1. Open purchase history; paginate until stop rule (all visible pages in lookback, or “no new orders since last import watermark”).
2. List rows give item id + title + paid; if shipping/tax/fees missing, open **View order details**.
3. Feed text/HTML into existing eBay order parsers → confirm queue.
4. Combined orders: one details page → multiple item numbers → same multi-copy bill matching rules as Oct panels spec.

## Confirm UX

- Headed run produces a **queue** of parsed purchases + attached bill documents (not auto-save).
- Collector confirms in My collection (existing hold/confirm patterns).
- Billing panel save still owns writing `collection_bill` / lines.
- Progress: packages/orders scanned, PDFs fetched, matched, unmatched, skipped (not shipped), auth errors.

### Delete / leave out (required)

Over-ingest and unrelated rows are expected. The collector must be able to throw them away without writing the shelf:

| Action | Behavior |
|---|---|
| **Leave out** (per row) | Remove that purchase/bill match from the pending queue (reuse `_remove_pending_purchases` / “Leave out”). |
| **Leave out selected / Leave out all pending** | Clear many or all pending import rows in one click. |
| **Dismiss package** | Mark Buyee package id `K…` (or eBay order id) as dismissed so headed re-runs skip it; optional “undo dismiss” list. |
| **Already on shelf** | “Remove from shelf” stays the shelf action; leave-out does **not** delete warehouse rows. |

Dismissed ids are account-scoped durable state (same store as watermarks). Leaving out a row that was only in the session queue does not require a watermark write; dismissing a whole package does.

## Watermarks / idempotency

Store per-account import cursors (e.g. last eBay purchase page date; set of ingested Buyee package ids) in local durable state (warehouse table or `~/.auction-etl/runtime/…` JSON — prefer warehouse if account-scoped). Re-runs skip unchanged package ids and already-billed listing ids unless “force re-read” is checked.

## Error handling

| Failure | Behavior |
|---|---|
| Buyee/eBay sign-in wall | Stop channel; tell operator to re-auth profile; keep other channel if independent |
| PDF download 403/empty | Record package id as failed; continue siblings |
| PDF parses 0 auction ids | Skip with message; do not invent matches |
| Shelf has no matching listing id | Park in unmatched queue (create owned_copy only if collector confirms bring-in) |

## Testing

- Unit: mybaggages list HTML fixture → package ids + pdfoutput URLs.
- Unit: multi-item PDF (existing `test_buyee_shipping_pdf_keeps_each_records_fees…`) still green; headed fetcher feeds same bytes.
- Contract: headed orchestrator calls existing parsers only (no second bill model).
- Manual smoke: one real Buyee package `K…` PDF download in headed mode → preview two rows when applicable.

## Docs

- RUNBOOK: headed purchase import; Buyee package PDF URL shape; re-auth.
- README My collection: headed import primary; file drop fallback.

## Implementation order

1. Buyee mybaggages list → package id discovery + pdfoutput download (headed).  
2. Wire PDFs into existing Buyee bill preview/confirm.  
3. eBay purchase history + order details headed walk.  
4. Watermarks + UI progress on My collection.  
5. Tests + RUNBOOK.

## Decisions locked

- Buyee invoices come from **package PDF** (`/mybaggages/pdfoutput/{K…}`), discovered under Package Information / Delivery — not from inventing a new bill format.
- Multi-item packages stay N shelf matches + shared package charges (Oct specs).
- Headed is primary; file drop is fallback.
- No silent writes; confirm queue required.
- Respect not-yet-shipped packages by skipping until billable.
- Collector can **delete/leave out** pending rows and **dismiss** whole packages/orders so over-ingest is recoverable.
