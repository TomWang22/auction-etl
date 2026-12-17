# Collection selection stay + highlight Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Keep the working Collection row highlighted and in place through Discogs Match / incomplete Save; only advance (nearest unfilled up/down) after a complete Save — without viewport jump on reload.

**Architecture:** Extract a tiny pure scroll-mode helper; teach `DataGrid` to force-scroll only when the selected id changes, and to nudge into view only when the same id refreshes off-screen. Wrap Shelf + Purchased selection grids in `.review-grid` so existing highlight CSS applies. Keep `closestUnfilledCopy` advance logic; set `focusKey` on the stay path so selection rebinds after acquisition/shelf reload.

**Tech Stack:** React 19, AG Grid React 33, TypeScript, Vite (`web/`), existing `collectionNav` helpers.

## Global Constraints

- Spec: `docs/superpowers/specs/2026-12-17-collection-selection-stay-design.md`
- Match / incomplete Save: stay on same `marketplace:listing_id`; no middle-scroll yank if already on screen
- Complete Save: advance via existing `closestUnfilledCopy` (nearest open; prefer unmatched on ties)
- Reuse Review highlight (`.review-grid` + `review-row-current`); do not invent a new palette
- No new frontend test runner (web has no vitest); verify with `npm run build` + manual checklist
- Do not commit unless the user explicitly asks
- Dual-run: rebuild `web/dist` and keep API on `:8501` after UI changes when verifying locally

## File map

| File | Responsibility |
|---|---|
| `web/src/lib/collectionNav.ts` | Add `selectionScrollMode(prevId, nextId)` pure helper |
| `web/src/components/DataGrid.tsx` | Use scroll mode + off-screen check instead of always `ensureNodeVisible(..., 'middle')` |
| `web/src/pages/CollectionPage.tsx` | Wrap Shelf + Purchased grids in `.review-grid`; set `focusKey` on stay (Match / incomplete Save) |
| `web/src/index.css` | No change unless `.review-grid` alone is insufficient (prefer no change) |

---

### Task 1: Scroll-mode helper

**Files:**
- Modify: `web/src/lib/collectionNav.ts` (append near `listingKey` / end of selection helpers)
- No automated test file (no web test harness); exercise via Task 2 build + manual checklist in Task 3

**Interfaces:**
- Consumes: none (pure strings)
- Produces: `selectionScrollMode(previousSelectedId: string | null | undefined, nextSelectedId: string | null | undefined): 'none' | 'if-needed' | 'middle'`

- [ ] **Step 1: Add the helper**

Append to `web/src/lib/collectionNav.ts`:

```typescript
/**
 * How hard DataGrid should scroll after selection / rowData sync.
 * - none: nothing selected
 * - if-needed: same listing after a data refresh — only nudge if off-screen
 * - middle: selection id changed (click or complete-Save advance) — bring into view
 */
export function selectionScrollMode(
  previousSelectedId: string | null | undefined,
  nextSelectedId: string | null | undefined,
): 'none' | 'if-needed' | 'middle' {
  const next = nextSelectedId || null
  if (!next) return 'none'
  const prev = previousSelectedId || null
  if (prev === next) return 'if-needed'
  return 'middle'
}
```

- [ ] **Step 2: Sanity-check TypeScript sees the export**

Run from `web/`:

```bash
cd /Users/tom/auction-etl/web && npx tsc -b --pretty false 2>&1 | tail -20
```

Expected: no errors referencing `selectionScrollMode` (full project may already be clean).

- [ ] **Step 3: Skip commit** (user did not request commits)

---

### Task 2: DataGrid conditional ensure-visible

**Files:**
- Modify: `web/src/components/DataGrid.tsx`

**Interfaces:**
- Consumes: `selectionScrollMode` from `../lib/collectionNav`
- Produces: DataGrid behavior — same `selectedRowId` API; scroll policy as above

- [ ] **Step 1: Import helper and track previous selected id**

At top of `DataGrid.tsx`, add:

```typescript
import { selectionScrollMode } from '../lib/collectionNav'
```

Inside the component, after `selectedRowIdRef`:

```typescript
  const previousSelectedIdRef = useRef<string | null | undefined>(undefined)
```

- [ ] **Step 2: Replace the always-middle ensureVisible effect body**

Replace the `useEffect` that syncs selection / calls `ensureNodeVisible` (currently depends on `[getRowId, rows, selectedRowId]`) with:

```typescript
  useEffect(() => {
    const api = apiRef.current
    if (!api) return

    let matchedNode: Parameters<GridApi<Row>['ensureNodeVisible']>[0] | null = null
    api.forEachNode((node) => {
      if (!node.data || !getRowId) {
        node.setSelected(false, false)
        return
      }
      const id = getRowId(node.data)
      const selected = Boolean(selectedRowId) && id === selectedRowId
      node.setSelected(selected, false)
      if (selected) matchedNode = node
    })
    api.redrawRows()

    const mode = selectionScrollMode(previousSelectedIdRef.current, selectedRowId)
    previousSelectedIdRef.current = selectedRowId

    if (!matchedNode || mode === 'none') return

    if (mode === 'middle') {
      api.ensureNodeVisible(matchedNode, 'middle')
      return
    }

    // if-needed: same listing after refresh — only nudge when off-screen
    const rowIndex = matchedNode.rowIndex
    if (rowIndex == null || rowIndex < 0) return
    const first = api.getFirstDisplayedRowIndex()
    const last = api.getLastDisplayedRowIndex()
    if (rowIndex < first || rowIndex > last) {
      api.ensureNodeVisible(matchedNode)
    }
  }, [getRowId, rows, selectedRowId])
```

- [ ] **Step 3: Build**

```bash
cd /Users/tom/auction-etl/web && npm run build 2>&1 | tail -25
```

Expected: `tsc -b && vite build` succeeds; new hashed `dist/assets/index-*.js`.

- [ ] **Step 4: Skip commit**

---

### Task 3: Collection highlight + stay focusKey

**Files:**
- Modify: `web/src/pages/CollectionPage.tsx` (Shelf DataGrid ~766, Purchased DataGrid ~1092, `handleAnatomySaved` ~333)

**Interfaces:**
- Consumes: existing `focusKey` / `listingKey` / `handleAnatomySaved`; DataGrid scroll behavior from Task 2
- Produces: visible current-row highlight; Match/incomplete Save rebinds selection via `focusKey` without advance

- [ ] **Step 1: Wrap Shelf selection grid**

Change the Shelf block from bare `<DataGrid ... />` to:

```tsx
          <div className="review-grid">
            <DataGrid
              rows={shelfRows}
              columns={shelfColumns}
              height={420}
              onRowClick={(row) => setSelectedShelf(row)}
              getRowId={(row) => `${row.marketplace}:${row.listing_id}`}
              selectedRowId={
                selectedShelf
                  ? `${selectedShelf.marketplace}:${selectedShelf.listing_id}`
                  : null
              }
            />
          </div>
```

- [ ] **Step 2: Wrap Purchased marks selection grid**

Same pattern around the Purchased marks `DataGrid` (the one with `onRowClick` / `selectedPurchased`). Do **not** wrap the Pending confirm grid (no selection) or Spend grid.

```tsx
            <div className="review-grid">
              <DataGrid
                rows={purchasedRows}
                columns={purchasedColumns}
                height={280}
                onRowClick={(row) => setSelectedPurchased(row)}
                getRowId={(row) => `${row.marketplace}:${row.listing_id}`}
                selectedRowId={
                  selectedPurchased
                    ? `${selectedPurchased.marketplace}:${selectedPurchased.listing_id}`
                    : null
                }
              />
            </div>
```

- [ ] **Step 3: Set focusKey on the stay path in `handleAnatomySaved`**

In `handleAnatomySaved`, when Match or incomplete Save returns early (`!notice?.advance || !notice.complete`), pin focus so reload reselects the same listing:

```typescript
      if (!notice?.advance || !notice.complete) {
        if (notice?.marketplace && notice?.listingId) {
          setFocusKey(listingKey(notice.marketplace, notice.listingId))
        }
        setAdvanceNote(notice?.message || null)
        return
      }
```

Leave the complete-Save branch unchanged (still uses `closestUnfilledCopy` + `setFocusKey(listingKeyFromRow(next))`).

- [ ] **Step 4: Build + restart dual-run API if verifying in browser**

```bash
cd /Users/tom/auction-etl/web && npm run build 2>&1 | tail -25
kill $(lsof -t -iTCP:8501 -sTCP:LISTEN) 2>/dev/null
sleep 1
cd /Users/tom/auction-etl && uv run python scripts/run_web_api.py --host 127.0.0.1 --port 8501
```

Expected: HTTPS `:8501` serves new `index-*.js`; `/api/health` → 200.

- [ ] **Step 5: Manual acceptance (spec checklist)**

On `https://127.0.0.1:8501/collection` → Acquisition → Purchased marks (and Shelf):

1. Click an incomplete / unmatched row → blue current-row highlight (left bar + fill like Review).
2. Discogs Match → editor shows “Matched from Discogs…”; **same** listing stays selected; grid does **not** leap to another row or yank to middle if the row was already visible.
3. Incomplete Save → same listing stays selected.
4. Complete Save (all anatomy gaps filled) → selection moves to nearest unfilled neighbor; that row is highlighted and visible.
5. Shelf tab behaves the same.

- [ ] **Step 6: Skip commit** unless user asks

---

## Spec coverage (self-review)

| Spec requirement | Task |
|---|---|
| Strong current-row highlight on Collection | Task 3 (`.review-grid`) |
| Match stays on same listing | Task 3 `focusKey` stay path + existing no-`advance` Match notice |
| Incomplete Save stays | Task 3 stay path |
| No middle-scroll yank on same-id refresh | Task 1 + Task 2 |
| Complete Save → `closestUnfilledCopy` up/down | Already in `handleAnatomySaved`; Task 3 leaves it |
| Shelf + Purchased same behavior | Task 3 both grids |
| No 300/268 / Discogs API changes | Not in plan |

**Placeholder scan:** none.  
**Type consistency:** `selectionScrollMode` → `'none' | 'if-needed' | 'middle'` used only in DataGrid as specified.
