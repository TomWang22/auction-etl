# Pending confirm: inspect → apply (blanks-only)

Date: 2026-12-17  
Status: approved — implemented  
Surface: React My collection → Acquisition (`Pending confirm`)

## Problem

Pending confirm accumulates eBay/Buyee/Discogs/etc. bills after paste or headed sync. Today the user has Classify / Land ready / Clear / Dismiss, but:

1. It is unclear that pending is a **holding bay** until the user is ready to move rows in.
2. Overlaps with existing acquisitions do not reliably **fill empty facts** then leave pending.
3. Clearing feels unsafe (wipe) vs integrate (ingest or fill).
4. Per-row questioning is too much friction.

## Goals

- **Safe integration loop:** each ingestion batch lands in pending → user inspects → one apply moves everything that can move → leftover stays for next pass.
- **Blanks only:** never overwrite a purchase field that already has a value (paid, delivered, price, currency, seller, billing note / cost lines).
- **Low friction:** no per-row “Fill vs Overwrite vs Land?” prompts. One primary action.
- **Junk out of the way:** unreadable / not-music / chrome titles dismiss automatically on apply.

## Non-goals

- Asking the user to choose overwrite vs fill per row.
- Auto-apply on every sync without inspection (headed sync / parse still only enqueue).
- Changing Streamlit My collection (React dual-run is the surface).

## Workflow

```text
ingest (paste / upload / headed sync)
        │
        ▼
   Pending confirm     ← user inspects here
        │
        │  [Apply pending]   (rename of Land ready matches)
        ▼
  for each row, automatic:
    1. match existing acquisition? → fill blanks only → leave pending
    2. else ready / unambiguous new_copy? → ingest as purchased mark → leave pending
    3. else junk / left_out? → dismiss
    4. else ambiguous (pick)? → stay in pending
        │
        ▼
  Purchased marks / shelf updated
  Pending count drops; residual rows wait for catalog fix or Discogs pick
```

Repeat for the next ingestion batch. **Clear pending** remains the explicit wipe escape. Per-row **Dismiss** remains for one-off drops.

## Matching rules (existing acquisition)

Prefer the first hit:

1. Same shop identity `(source, external_id)` already on `owned_copy` or purchased `auction_collector`.
2. Same marketplace listing already `manual_purchased`.
3. Catalog fold match to an **incomplete** purchased mark / inventory stub (empty paid or price), including `discogs` / `log` stubs — so an eBay bill can fill a Discogs-only stub’s blanks without creating a duplicate priced row when a stub is the shelf copy of record.

If multiple incomplete stubs share a catalog, do **not** guess: leave the pending row (or land as new shop copy only when status is `ready` on a warehouse listing). Prefer shop-id / listing match over catalog.

## Blanks-only write policy

For a matched existing row, write only when the target field is null/blank:

| Field | Rule |
|---|---|
| `paid_on` / `manual_purchase_date` | `COALESCE(existing, bill)` |
| `delivered_on` / `manual_delivered_on` | `COALESCE(existing, bill)` |
| `paid_amount` / `manual_purchase_price` | fill only if existing is null |
| `paid_currency` / `manual_purchase_currency` | fill only if existing is null (when price is filled or already present) |
| `seller` (auction / owned_copy) | fill only if existing is null/blank/`log`/`discogs` placeholder |
| `billing_note` / `manual_purchase_notes` | if existing empty → set note; if existing present → merge **missing** cost lines only (Shipping/Tax/Order total), never replace whole note or change amounts already printed |

Do **not** use today’s `line_price_replaces_shelf` overwrite on this apply path.

After a successful fill (any field written) **or** a pure already-owned match with nothing left to fill, remove the row from pending.

## Ingest (new purchase)

Unchanged intent of current `ready` / unambiguous `new_copy` landing:

- `ready` → `mark_listing_purchased` + anatomy from bill.
- `new_copy` with catalog or single pressing (or title-only facebook/log/discogs/typed) → `save_owned_copy` + anatomy.
- Multi-pressing `pick` → stay pending until existing Land pick UI.

## UI copy

- Rename primary button: **Apply pending** (subtitle/tooltip: “Fill empty facts on matches, land ready rows, dismiss junk — blanks only”).
- Pending panel helper text: “New ingestions wait here. Inspect, then Apply pending when the batch looks right.”
- Keep Classify for diagnostics / pick list; Apply pending may re-classify internally so the user does not have to click Classify first.
- Result toast: counts for filled / landed / dismissed / still pending.

## API

Extend `POST /api/collection/import/land-ready` (keep route for compatibility; optional alias `apply-pending`):

- Same response shape plus clearer `filled` / `landed` / `dismissed` / `pending`.
- Internally: classify → blanks-only fill on already/backfill **and** catalog↔incomplete stub matches → land ready/new_copy → dismiss left_out → save remaining queue.

## Tests

- Blanks-only: existing price kept when bill has a different price; empty delivered filled from bill.
- Catalog stub fill: eBay pending with catno fills incomplete `discogs`/`log` stub dates/price without wiping stub marketplace.
- Ready land still creates purchased mark and clears pending id.
- Junk `left_out` dismissed on apply.
- Ambiguous pick remains pending.
- Note merge adds missing Shipping line without replacing existing Tax line.

## Out of scope / later

- Auto-apply after headed sync.
- Seller username scrape when bill has no seller.
- Deduping two fully priced copies of the same catno (user keeps both unless they dismiss).
