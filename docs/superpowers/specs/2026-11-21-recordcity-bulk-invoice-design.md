# Record City JP bulk invoice → per-copy bills

**Date:** 2026-11-21  
**Status:** Approved  
**Scope:** Workstream C

## Problem

Record City emails/receipts list dozens of LPs with per-line yen, then one shared shipping and invoice total (Momoe bulk example: ~50 lines, `[Purchase Total]`, `[Shipping]`, `[Invoice Total]`). Collectors need every line as its own confirm-queue row with item ¥ kept and shipping allocated fairly — plus Leave out for lines that are not theirs.

## Existing behavior (keep)

`collection_import._record_city_order_rows` already:

- Parses `1 LP JP ¥ … Title (LABEL) (CATALOG) (lineId)` lines
- Splits `[Shipping]` / `[Estimated Shipping Fee]` across lines by item weight
- Attaches shared `[Invoice Total]` into billing notes
- Uses trailing shop line ids as `external_id` when present

## Gaps to close

1. **Glued yen forms** such as `JP￥1380` (no space) already canonicalize in most cases; add regression coverage for the Momoe paste shape (`[Payment Method]`, dashed separators, `JP￥`).
2. **Trailing line id must win** even when catalog tokens are awkward (`SOLL 208`, fullwidth dashes, typo titles) — never fall back to a hash id when `(digits)` is present.
3. **Leave out** (per row + Leave out all) is the delete path for over-ingest; Document in ENGINEERING/README.
4. Do **not** invent a second bill model; stay on `ParsedPurchase` + existing shelf confirm.

## Non-goals

- Headed scrape of Record City account (file/paste is enough for C).
- Discogs title toughness (D).
- Changing Buyee package allocation.

## Testing

- Fixture from Momoe-style invoice (subset + full shipping math).
- Assert every trailing `(digits)` becomes `external_id`, catalogs fold, shipping shares sum to `[Shipping]`.

## Docs

- ENGINEERING §7 My collection: headed Buyee/eBay + Record City bulk + leave-out.
- README My collection bills section: same.
