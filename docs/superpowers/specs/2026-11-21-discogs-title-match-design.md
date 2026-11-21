# Tougher Discogs match + same-title matrix fill

**Date:** 2026-11-21  
**Status:** Implemented  
 
**Scope:** Workstream D  
**Builds on:** `2026-09-22-discogs-pressing-fill-design.md`, existing `fill_same_catalog_identities` / `propagate_catalog_identity_to_siblings`

## Problem

Shop titles and Discogs titles disagree (Record City romanization, typos like `Yamguchi`, JP/EN mixes). Catalogs on invoices are often right once parsed, but when a copy still lacks catalog/matrix, the collector re-searches Discogs for every sibling of the **same album**.

Today identity is copied across copies that share a **folded catalog**. That misses the case: copy A already has Discogs identity (including `matrix_number` from the API); copy B is the same title/artist but empty catalog — B should inherit A’s catalog **and** matrix without another Discogs call.

## Goals

1. **Same-title sibling fill** — If one owned/purchased copy has a `pressing_id` (or Discogs-backed catalog + matrix) and another copy on the account shares the same canonical title (+ artist when present) and still lacks identity, copy catalog / matrix / pressing assignment from the donor. Condition stays per copy.
2. **Tougher title keys for search** — Expand alias/romanization folds used when Discogs is searched for leftover catalogs (Record City Hepburn variants, common typo aliases). Prefer **catalog (+ artist)** search when a catalog exists; title search only as fallback.
3. **No weak auto-assign** — Unique catalog hit or operator click still required for *new* Discogs searches. Sibling copy is reuse of an already-accepted pressing, not a new guess.
4. **Speed** — One Discogs hit per pressing family; siblings fill from warehouse + API payload already stored on `pressing_identity.matrix_number`.

## Non-goals

- Auto-assign from ambiguous title-only Discogs shortlists.
- Changing completeness (obi/insert) from Discogs notes.
- Headed purchase ingest (B) or Record City line parsing (C).

## Design

### Same-title groups

Add `title_identity_groups(rows)` parallel to `catalog_identity_groups`:

- Key: `(canonical_artist_key(artist), canonical_title_key(album or listing title))` (ignore empty titles).
- Donor: any row in the group with `pressing_id` and/or non-empty matrix/catalog from Discogs.
- Recipients: rows in the group missing `pressing_id` or missing catalog/matrix.

`fill_same_title_identities(...)` copies donor pressing + anatomy identification fields (catalog, region, discs, pressing type, media) the same way catalog siblings do. Prefer catalog-group fill first; then title-group fill for leftovers.

Wire into the existing My collection “fill same catalog” action (rename/caption to cover same title) or run both in one button.

### Search toughness (when still searching)

- Keep `search_user_catalog` / Record City `_record_city_queries` alias lists; add verified typo aliases only when tested (`Yamguchi`→`Yamaguchi`, etc.).
- When filling matrix onto a pressing that was assigned without identifiers, keep using existing `pull matrix from Discogs` path (`identifiers` Matrix/Runout → `pressing_identity.matrix_number`), then propagate to title/catalog siblings.

### Evidence rule

Sibling fill is allowed only when the donor pressing is already linked (`pressing_id` set from a prior unique match or operator click). Do not invent a pressing from title similarity alone.

## Testing

- Unit: two shelf rows, same canonical title, donor has pressing_id + matrix; fill copies matrix/catalog to recipient; different titles do not copy.
- Unit: catalog group still wins when both catalog and title could match.
- Regression: existing `fill_same_catalog_identities` tests stay green.

## Docs

- ENGINEERING §6/§7: same-title inherits Discogs matrix/catalog from donor copy.
- README My collection: same-title speed fill.
