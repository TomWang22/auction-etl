# Fold-in: Discogs C + lot delivery + My Collection columns

**Date:** 2026-11-21  
**Status:** Approved  
**Builds on:** `2026-11-21-discogs-title-match-design.md`, `2026-11-21-signed-in-backfill-foldin.md`

## Live order (locked)

1. **Refresh marketplace sales** — catch up **2026-10-06 → today** (warehouse gap since restore).
2. **Purchase history into My Collection** — eBay headed purchase history; Buyee Package Information → auto-fetch each package PDF; Record City JP invoice paste; **manual add** remains for Facebook / private / anything not in those channels.
3. **Discogs after** — approach **C (hybrid)** as a post-ingest extension to restore identity lost since the restore. Not interleaved with refresh or purchase ingest.

## Product language

- User-facing: **My Collection**.
- Code may say “shelf”; that is the owned-copy list inside My Collection only.

## What we fill (not order id as a product field)

`order_id` (Buyee package key, eBay order id, Record City order number) is an **internal join** so siblings can share dates and shipping. It can be disposed from the operator’s mental model. Success is filling My Collection DB columns on each owned copy: item price, paid_on, delivered_on, shipping/fees, catalog, media, Discogs pressing/matrix, condition, etc.

## Bulk-lot delivery (approved)

- Setting **Delivered on** (and order paid-on) on **any one** copy in a purchase lot stamps **all** sibling copies of that lot by default.
- Explicit multiselect “only these copies” is the opt-out for split shipments.
- Record City / Buyee / eBay multi-item intakes must keep the internal order key long enough to find siblings when saving dates.

## Discogs C (approved, post-ingest)

- One Discogs search per leftover unique folded catalog.
- Auto-assign only when the catalog locks a **single** release.
- Same-catalog and same-title siblings inherit that accepted `pressing_id` (matrix already on `pressing_identity` from the API).
- Ties, promo vs stock, title-only, and weak manual/Facebook rows → operator pick.
- Never invent a pressing from title similarity alone.
