# Collection selection stay + highlight

Date: 2026-12-17  
Status: approved (approach); awaiting spec review before plan/implementation

## Problem

On My collection (Shelf and Purchased marks):

1. The working row does not visually stand out the way Review does — Collection grids are not under `.review-grid`, so `review-row-current` styles never apply.
2. After Discogs Match (or any acquisition/shelf reload while still incomplete), the grid jumps: `DataGrid` always calls `ensureNodeVisible(..., 'middle')` whenever `rows` or `selectedRowId` changes. Sort can also move the row, so the user loses place in the list.

## Goals

- While a listing is still unfinished (unmatched and/or anatomy incomplete), keep selection on that listing and do not jump the viewport away after Match or incomplete Save.
- When the copy becomes complete on Save, move selection to the nearest still-unfilled neighbor (up or down), using the existing closest-unfilled helper.
- Selected / current working row must be clearly highlighted on Collection grids (same visual language as Review).

## Non-goals

- Changing Purchased marks vs Copies counting (300 vs 268).
- Changing Discogs match/apply API behavior or anatomy gap rules.
- Auto-advancing on Match even if anatomy happens to look complete after paint (Match stays put; only complete Save advances).
- Pinning rows to the top of the grid or freezing absolute scroll pixels as the primary strategy.

## Behavior

| Moment | Selection | Scroll |
|---|---|---|
| Click a row | That row is current; strong highlight | Normal click behavior |
| Discogs Match | Stay on same `marketplace:listing_id` | Do not force middle-scroll; only ensure visible if the node is off-screen |
| Incomplete Save | Stay on same listing; overlay/gaps update | Same as Match |
| Complete Save | Advance to `closestUnfilledCopy` (nearest open; prefer unmatched on ties) | Ensure the *next* row is visible |
| No other open copies | Stay on the completed row | No jump |

Same rules for Shelf editor and Purchased marks editor.

## Design (approach 1 — keep place + highlight)

### Highlight

- Wrap Collection `DataGrid` instances that support selection (Shelf, Purchased marks) in a container that applies Review’s current-row styles (e.g. `className="review-grid"` or shared CSS that does not depend on Review-only layout).
- Keep using `selectedRowId` + `review-row-current` row class rules already in `DataGrid`.

### Stay put on Match / incomplete Save

- `CollectionAnatomyEditor` already emits `advance: complete` only on Save when `shelfAnatomyFilled`; Match `onSaved` has no `advance`. Keep that.
- `handleAnatomySaved` already only advances when `notice.advance && notice.complete`. Keep that.
- Fix the jump in `DataGrid`: on `rows` / selection sync, do **not** always `ensureNodeVisible(node, 'middle')`. Prefer:
  - After selection change initiated by the user or by complete-Save advance: ensure the selected node is visible (middle or nearest edge is fine for advance).
  - After data refresh with the **same** selected id: only ensure visible if the node is not already in the viewport (no middle force).

Optional hardening: when refreshing after Match/incomplete Save, set `focusKey` to the current listing so selection rebinds if row object identity changes.

### Advance when complete

- Reuse `closestUnfilledCopy` / `shelfAnatomyFilled` in `web/src/lib/collectionNav.ts` — no new neighbor algorithm.
- After advance, scroll the new selection into view once.

## Files likely touched

- `web/src/components/DataGrid.tsx` — conditional ensure-visible (same id refresh vs new selection).
- `web/src/pages/CollectionPage.tsx` — `.review-grid` (or equivalent) on Shelf + Purchased grids; keep focus on current listing across reload.
- `web/src/index.css` — only if Collection needs a shared highlight class outside `.review-grid`.
- Tests: extend or add a small front-end/unit test around stay-vs-advance if a harness already covers `collectionNav` / save notice; otherwise manual verify checklist below.

## Acceptance

1. Selecting an incomplete Purchased mark shows a clear current-row highlight.
2. Applying a Discogs hit updates the editor (“Matched from Discogs…”) but the same listing stays selected and the grid does not leap to another row or yank scroll to middle if the row was already on screen.
3. Incomplete Save keeps the same listing selected.
4. Complete Save moves to the nearest unfilled copy (above or below per existing helper) and that row is selected + visible.
5. Shelf grid behaves the same way.

## Out of scope follow-ups

- Treating `log:` Unknown-artist stubs as tracked Copies (separate from this UX).
- Dismissing eBay junk titles from Purchased marks automatically.
