# Collector save hop, toast seller, and post-save latency (RCA + PCA)

Date: 2026-12-05  
Status: approved for planning after user review of this spec  
Surface: Streamlit **Review marketplace sales** (`app/collector_review.py`, `app/collector_review_support.py`)

## Problem statement

After **Save collector record**:

1. The UI feels stuck / “scrolls forever” while Streamlit stays in a running state.
2. Hop after save should land on the next listing that still lacks a Status ✓ (below first, else above).
3. The success toast omits the seller (e.g. `Saved Yahoo Auctions, MR2267` with no who sold it).

User decisions:

- Hop on **every successful save**, filtered to rows **without ✓** (option A).
- Discogs: **defer auto-search** on the newly opened neighbor until interaction (A), **and** stop Discogs completion from wiping the review cache / forcing heavy full reloads (B) — i.e. fix both.
- Require a written **RCA** and **PCA**, not a patch-only fix.

## Goals / non-goals

### Goals

- Seller visible in save/match success toast.
- Post-save hop prefers the next unchecked listing in the current review pile.
- Save → hop feels fast: no automatic Discogs search on the neighbor.
- When Discogs *does* run (manual Search or later interaction), finishing must not clear `load_records` or force a multi-second full rebuild (same class of fix already applied to “Use this”).
- Timed RCA evidence before claiming the lag is fixed: which layer dominates wall clock.

### Non-goals (this pass)

- Rewriting the entire Review page to fragment-only tab rendering.
- Changing what ✓ means in `review_progress()` (glyph semantics stay).
- Changing Notes fields’ role in completeness (collector / pressing notes stay optional for hop).
- Broader Insights/admin query optimization beyond what falls out of stopping cache wipes.

---

## RCA — Root Cause Analysis

### Symptoms

| Symptom | Operator experience |
|---|---|
| Long update | Spinner / faded page after Save |
| “Scrolls forever” / stuck | AgGrid re-scroll + repeated app reruns while Discogs polls |
| Toast incomplete | Marketplace + catalog/matrix only; no seller |
| Wrong next row (when remaining unused) | Hop can open an already-✓ neighbor because `_advance_to_neighbor(identity)` passes `remaining=None` |

### Causal chain (latency)

```
Save button (fragment continues)
  → DB upsert (usually small)                         [Layer 1]
  → remember_review_save_patch (✓ overlay)            [cheap]
  → _advance_to_neighbor(identity)  # remaining=None  [Layer hop]
  → set_notification + st.rerun(scope="app")          [Layer 2]
  → Full page rebuild (filters, metrics, all tabs,
     AgGrid ensureIndexVisible)                       [Layer 2]
  → Neighbor editor opens render_identity_shortlist
  → Auto _ensure_discogs_job + @st.fragment(run_every="1s")
                                                      [Layer 3]
  → On Discogs done: invalidate_review_records()
       = load_records.clear() + drop save patches
    + st.rerun(scope="app")                           [Layer 4]
  → Cold load_records (TTL 180s) multi-query rebuild  [Layer 4]
  → Optional: live ingest refresh fragment every 3s
       also invalidate_review_records()               [Layer 5]
```

### Layer findings

| Layer | Mechanism | Verdict |
|---|---|---|
| **1. DB write** | `save_collector_record` via `account_transaction` | **Not primary.** Single upsert; no evidence it alone explains multi-second “stuck.” |
| **2. Full-app rerun** | `st.rerun(scope="app")` after every save; all tab bodies run | **Contributing.** Always paid once per save; acceptable if it is the *only* heavy step. |
| **3. Discogs auto-start on neighbor** | Unmatched + named release → `_ensure_discogs_job` + 1s poll | **Primary UX hang.** Save “opens listing below,” then immediately “Searching Discogs…” with continuous fragment activity. |
| **4. Discogs done → cache wipe** | `_poll_discogs_search` calls `invalidate_review_records()` then full app rerun | **Primary latency amplifier.** Same anti-pattern already documented for “Use this” (`_commit_discogs_choice`): clearing `load_records` forced a multi-second rebuild and felt broken. Also **destroys** `REVIEW_SAVE_PATCHES_KEY`, so ✓ overlays from the save can vanish until SQL catches up. |
| **5. Live refresh fragment** | `rerun_review_while_refresh_active` every 3s while ingestion active | **Situational.** Can stack on 2–4 during Refresh marketplace sales; not required for the idle Save case but must not regress. |

### Root causes (concise)

1. **Latency RC:** Post-save navigation opens a neighbor that **auto-starts Discogs**, and Discogs completion **invalidates the full Review dataset cache**, forcing a cold rebuild + full-app rerun — after the page already paid for one full-app rerun on save.
2. **Hop RC:** `_advance_to_neighbor` is called **without a `remaining` set**, so “open” means “any other pile row,” not “rows still lacking ✓.”
3. **Toast RC:** `collector_save_subject()` has no `seller` parameter; seller exists on `selected["seller"]` but is never passed into the notice.

### Why this is not “Postgres is slow”

The codebase already proved the expensive part is **cache invalidation + full dataset reload**, not the collector upsert: `_commit_discogs_choice` explicitly avoids `load_records.clear()` for that reason. Discogs poll still does the opposite.

### RCA measurement plan (must run during implementation)

Add short, structured timing logs (dev-visible / `logs/` or stdout) around one Save→hop cycle:

1. `save_db_ms` — upsert wall time  
2. `post_save_rerun_mark` — timestamp when `st.rerun` requested  
3. `load_records_ms` — cache hit vs miss + duration on next render  
4. `discogs_autostart` — true/false for neighbor identity  
5. `invalidate_on_discogs_done` — true/false + `load_records_ms` after  

**Pass criteria for RCA close-out:** one captured cycle showing Layer 1 ≪ Layer 2, and (before fix) Layer 3/4 present; after fix, Layer 3 autostart false on hop and Layer 4 invalidate absent on Discogs done.

---

## PCA — Permanent Corrective Actions

### PCA-1 — Seller in notification (defect fix)

- Extend `collector_save_subject(...)` with optional `seller=`.
- Format: include seller when present, e.g. `Saved Yahoo Auctions, MR2267 · sold by {seller}.` (exact punctuation can match existing short style; seller must be unambiguous).
- Pass `selected["seller"]` from the save handler for both Save and Mark matched notices.
- Tests: subject helper unit tests with/without seller.

### PCA-2 — Hop only to unchecked pile rows (behavior fix)

- On successful Save / Mark matched, build `remaining` = identities in `_review_pile_identities` whose current Status glyph is **not** ✓, after applying `remember_review_save_patch` for the just-saved row (so the saved row is excluded as ✓).
- Call `_advance_to_neighbor(identity, remaining=remaining)`.
- Existing `next_open_listing` order stays: **below first, then above**.
- If no remaining unchecked rows: clear selection / “pile is clear” messaging (keep current clear/empty behavior).
- Tests: `next_open_listing` with remaining; save-path unit/integration covering remaining construction if extracted.

### PCA-3A — Defer Discogs auto-search after post-save hop (prevent recurrence of Layer 3)

- When opening a listing via post-save `_advance_to_neighbor`, set a per-identity defer flag (e.g. `_discogs_defer_until_interact:{identity}`).
- `render_identity_shortlist` must **not** call `_ensure_discogs_job` while defer is set.
- Clear defer on explicit operator interaction: **Search this listing** (any variant), media change that forces search, or an explicit “search now” path already present.
- Manual open of a row from the grid/sidebar does **not** inherit defer (only post-save hop sets it), unless product later expands — out of scope.
- Neighbor still shows the editor form immediately; Discogs area shows idle/manual Search, not “Searching…”.

### PCA-3B — Discogs completion must not wipe Review cache (prevent recurrence of Layer 4)

- Change `_poll_discogs_search` (and any sibling poll that mirrors it) so **`done` does not call `invalidate_review_records()`**.
- Prefer: mark session search state, load shortlist for the open identity, patch row display if needed (same overlay family as save / Use this), then **`st.rerun(scope="fragment")`** or the narrowest rerun that refreshes the shortlist UI.
- Preserve save patches: never clear `REVIEW_SAVE_PATCHES_KEY` as a side effect of Discogs finishing.
- Align with the documented contract on `_commit_discogs_choice`: Discogs UI actions must not force multi-second `load_records` rebuilds.
- Live ingest refresh (`rerun_review_while_refresh_active`) may still invalidate — that path is about new marketplace rows, not Discogs shortlist. Do not weaken it in this PCA unless measurement shows false coupling; document the distinction.

### PCA-4 — Evidence and regression guards

- Keep the timing hooks (or a slim subset) behind an env flag if noisy, e.g. `AUCTION_REVIEW_SAVE_TIMING=1`.
- Tests:
  - `collector_save_subject` includes seller.
  - Neighbor remaining skips ✓ rows.
  - Deferred Discogs: ensure job not started when defer flag set; started after Search click clears flag.
  - Discogs poll done path: assert no `invalidate_review_records` / `load_records.clear` (AST or monkeypatch).
- Manual check: Save on a filled MR* Yahoo row → toast has seller → hops to unchecked neighbor → no Discogs spinner until Search → clicking Search works → Status ✓ patches remain without multi-second blank rebuild.

### Permanent vs symptomatic

| Action | Type |
|---|---|
| Seller in toast | Permanent defect fix |
| Remaining = non-✓ pile | Permanent behavior fix |
| Defer Discogs on hop | Permanent prevention of Layer 3 after save |
| Stop invalidate on Discogs done | Permanent prevention of Layer 4 (root amplifier) |
| Timing logs + tests | Permanent detection / regression PCA |
| “Make spinner prettier” / longer cache TTL only | **Rejected** — symptomatic, does not remove RC |

---

## Design details

### Toast

`collector_save_subject` remains the single label builder. Add seller as an optional clause so marketplace + identity/title stay first; seller trails when present.

### Remaining set

Source of truth for “has ✓”:

1. Apply in-session `REVIEW_SAVE_PATCHES_KEY` overlays (just-saved row is ✓).
2. Use `recent_change_display == "✓"` on the in-memory review frame used for the pile (same glyph the Status column shows), not a new completeness schema.

Do not redefine `review_progress()` in this work.

### Discogs defer flag lifecycle

```
save success
  → patch saved row ✓
  → pick neighbor from remaining non-✓
  → set defer[neighbor]=True
  → app rerun
  → shortlist sees defer → show Search CTA, no job
operator clicks Search (or force path)
  → clear defer
  → existing job + poll path
poll done
  → NO invalidate_review_records
  → shortlist/session update + narrow rerun
```

### Out of scope follow-ups (explicit backlog)

- Fragment-scoped save rerun so tabs/Insights are not rebuilt every Save (Layer 2 reduction).
- Admin Insights query caching.
- Changing auto-search policy for first-time grid opens (only hop-defer is in scope).

---

## Implementation order

1. RCA timing hooks (prove layers on one local Save).  
2. PCA-1 seller toast + tests.  
3. PCA-2 remaining non-✓ hop + tests.  
4. PCA-3A defer Discogs on hop + tests.  
5. PCA-3B remove invalidate on Discogs done + tests; re-measure.  
6. PCA-4 manual checklist + timing close-out in plan notes / RUNBOOK one-liner if operators need the env flag.

## Success criteria

- Toast includes seller when known.
- After Save, next open listing lacks ✓ (below preferred).
- Post-save hop does not auto-start Discogs.
- Discogs completion does not clear `load_records` or drop save patches.
- Timing capture shows Layer 4 gone on Discogs done; Save→usable-neighbor without “Searching Discogs…” unless requested.

## Spec self-review

- No TBD placeholders for required behavior.
- RCA layers match code paths (`invalidate_review_records`, `_poll_discogs_search`, `_advance_to_neighbor`, `collector_save_subject`).
- PCA-3A/3B both required (user A+B); Layer 2 full rewrite explicitly deferred.
- Hop “fully filled notes optional” is satisfied by “every save + non-✓ remaining,” not a new completeness gate.
- Conflict check: live refresh may still invalidate — documented as intentional and separate from Discogs.

## RCA close-out (2026-12-05 implementation)

Code + regression evidence (AST/unit):

- `_poll_discogs_search` no longer calls `invalidate_review_records()`; uses `st.rerun(scope="fragment")` and logs `discogs_done invalidated=False` when timing is on.
- `_advance_to_neighbor` sets Discogs defer and logs `discogs_autostart deferred=True`.
- Save path logs `save_db_ms` and `post_save_rerun` with remaining non-✓ count.
- Seller clause covered by `tests/test_collector_save_subject.py`.
- Non-✓ hop + defer + no-invalidate covered by `tests/test_collector_review_dataset.py`.

Live Streamlit timing sample: capture with `AUCTION_REVIEW_SAVE_TIMING=1` on next Save in Review (see RUNBOOK). Expected lines after this PCA:

```
REVIEW_SAVE_TIMING event=save_db_ms ms=<small> identity=...
REVIEW_SAVE_TIMING event=post_save_rerun identity=... moved=below|above remaining=<n>
REVIEW_SAVE_TIMING event=discogs_autostart identity=<neighbor> deferred=True
```

No `discogs_done invalidated=True`. Operator Search may later emit `discogs_done invalidated=False`.
