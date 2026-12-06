# Collector Save Hop, Seller Toast, and Post-Save Latency Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** After Save, show the seller in the toast, hop only to pile rows that still lack a Status ✓, defer Discogs auto-search on that neighbor until interaction, and stop Discogs completion from wiping the Review `load_records` cache — with timing evidence that the lag layers match the RCA.

**Architecture:** Keep the existing save → patch → neighbor → `st.rerun(scope="app")` flow. Extend `collector_save_subject` for seller. Build a `remaining` set of non-✓ pile identities (after save patches) and pass it into `_advance_to_neighbor`. Set a per-identity Discogs defer flag on post-save hop; clear it only on explicit Search / force paths. Change `_poll_discogs_search` so `done` updates session/shortlist without `invalidate_review_records()`. Add optional timing logs behind `AUCTION_REVIEW_SAVE_TIMING=1`.

**Tech Stack:** Python, Streamlit session state, pytest, pandas review frame overlays.

## Global Constraints

- Keep imports at module top level; no inline imports.
- Do not redefine `review_progress()` glyph semantics; ✓ means Status `recent_change_display == "✓"` after overlays.
- Do not clear `REVIEW_SAVE_PATCHES_KEY` as a side effect of Discogs finishing.
- Live ingest refresh (`rerun_review_while_refresh_active`) may still call `invalidate_review_records()` — leave that path alone.
- Manual grid/sidebar open does not set Discogs defer; only post-save hop does.
- Spec: `docs/superpowers/specs/2026-12-05-collector-save-hop-perf-design.md`.

---

## File map

| Path | Role |
| --- | --- |
| `app/collector_review_support.py` | `collector_save_subject(seller=…)`; helper to list unchecked pile identities |
| `app/collector_review.py` | Timing hooks; remaining hop; Discogs defer flag; poll without cache wipe |
| `tests/test_collector_save_subject.py` | Seller toast cases |
| `tests/test_collector_review_dataset.py` | Hop remaining, defer AST, poll no-invalidate AST; update existing `_advance_to_neighbor(identity)` assertions |
| `docs/RUNBOOK.md` | One-liner for `AUCTION_REVIEW_SAVE_TIMING=1` if operators need it |

---

### Task 1: RCA timing helper (opt-in)

**Files:**
- Modify: `app/collector_review.py` (near other session helpers ~1700)
- Modify: `tests/test_collector_review_dataset.py`
- Test: `tests/test_collector_review_dataset.py`

**Interfaces:**
- Consumes: `os.environ.get("AUCTION_REVIEW_SAVE_TIMING")`
- Produces: `review_save_timing_enabled() -> bool`, `log_review_save_timing(event: str, **fields: Any) -> None`

- [ ] **Step 1: Write the failing test**

```python
def test_review_save_timing_logs_only_when_enabled(monkeypatch, capsys):
    from app import collector_review as review

    monkeypatch.delenv("AUCTION_REVIEW_SAVE_TIMING", raising=False)
    review.log_review_save_timing("save_db_ms", ms=12)
    assert "REVIEW_SAVE_TIMING" not in capsys.readouterr().out

    monkeypatch.setenv("AUCTION_REVIEW_SAVE_TIMING", "1")
    review.log_review_save_timing("save_db_ms", ms=12, identity="yahoo:1")
    out = capsys.readouterr().out
    assert "REVIEW_SAVE_TIMING" in out
    assert "save_db_ms" in out
    assert "ms=12" in out
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/python -m pytest tests/test_collector_review_dataset.py::test_review_save_timing_logs_only_when_enabled -v`  
Expected: FAIL with `AttributeError` for `log_review_save_timing`.

- [ ] **Step 3: Implement timing helpers**

```python
def review_save_timing_enabled() -> bool:
    return os.environ.get("AUCTION_REVIEW_SAVE_TIMING", "").strip() in {
        "1",
        "true",
        "TRUE",
        "yes",
    }


def log_review_save_timing(event: str, **fields: Any) -> None:
    if not review_save_timing_enabled():
        return
    parts = [f"REVIEW_SAVE_TIMING event={event}"]
    for key, value in fields.items():
        parts.append(f"{key}={value}")
    print(" ".join(parts), flush=True)
```

Call sites in later tasks: after upsert (`save_db_ms`), before `st.rerun` (`post_save_rerun`), inside `load_records` only if cheap — prefer logging cache hit/miss at the top of the page load path that already calls `load_records` when timing enabled (optional single print in the caller that assigns `records = load_records(...)` if that is clearer than wrapping the cached function).

- [ ] **Step 4: Run test to verify it passes**

Run: `.venv/bin/python -m pytest tests/test_collector_review_dataset.py::test_review_save_timing_logs_only_when_enabled -v`  
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add app/collector_review.py tests/test_collector_review_dataset.py
git commit -m "$(cat <<'EOF'
Add opt-in Review save timing logs for post-save RCA.

EOF
)"
```

---

### Task 2: Seller in save toast (PCA-1)

**Files:**
- Modify: `app/collector_review_support.py` (`collector_save_subject` ~1051)
- Modify: `app/collector_review.py` (subject assembly ~7286 and mark-matched notice)
- Modify: `tests/test_collector_save_subject.py`
- Test: `tests/test_collector_save_subject.py`

**Interfaces:**
- Consumes: existing `collector_save_subject` kwargs
- Produces: `collector_save_subject(..., seller: Any = None) -> str` appending ` · sold by {seller}` when seller is non-empty

- [ ] **Step 1: Write the failing tests**

```python
def test_save_subject_includes_seller_when_present() -> None:
    assert (
        collector_save_subject(
            marketplace="yahoo",
            matrix="MR2267",
            seller="face_records",
            listing_id="x",
        )
        == "Yahoo Auctions, MR2267 · sold by face_records"
    )


def test_save_subject_omits_seller_when_blank() -> None:
    assert (
        collector_save_subject(
            marketplace="yahoo",
            matrix="MR2267",
            seller="  ",
            listing_id="x",
        )
        == "Yahoo Auctions, MR2267"
    )
```

(Use the exact `marketplace_source_label("yahoo")` string already expected by neighboring tests — if it is `"Yahoo Auctions"`, keep that.)

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/bin/python -m pytest tests/test_collector_save_subject.py::test_save_subject_includes_seller_when_present tests/test_collector_save_subject.py::test_save_subject_omits_seller_when_blank -v`  
Expected: FAIL (unexpected subject string / TypeError for unknown kwarg).

- [ ] **Step 3: Implement seller clause**

In `collector_save_subject`, add `seller: Any = None`. After building the base label (every return path), wrap via a local helper:

```python
def _with_seller(label: str) -> str:
    who = clean_text(seller)
    if not who:
        return label
    return f"{label} · sold by {who}"
```

Apply `_with_seller(...)` on every return. In the save handler, pass `seller=selected.get("seller")` into `collector_save_subject(...)`.

- [ ] **Step 4: Run full subject tests**

Run: `.venv/bin/python -m pytest tests/test_collector_save_subject.py -v`  
Expected: PASS (update any existing assertions only if a return path accidentally changed).

- [ ] **Step 5: Commit**

```bash
git add app/collector_review_support.py app/collector_review.py tests/test_collector_save_subject.py
git commit -m "$(cat <<'EOF'
Include seller in collector save toast subjects.

EOF
)"
```

---

### Task 3: Hop only to non-✓ pile rows (PCA-2)

**Files:**
- Modify: `app/collector_review_support.py` (near `next_open_listing` ~538)
- Modify: `app/collector_review.py` (`_advance_to_neighbor` call sites after save ~7340 and ~7364)
- Modify: `tests/test_collector_review_dataset.py` (update AST asserts that require bare `_advance_to_neighbor(identity)`)
- Test: `tests/test_collector_review_dataset.py`

**Interfaces:**
- Consumes: pile identities `list[str]`, frame with `marketplace`, `listing_id`, `recent_change_display`; session save patches already applied to the frame used for Status
- Produces: `unchecked_review_identities(pile: list[str], frame: pd.DataFrame) -> set[str]` — identities in `pile` whose `recent_change_display` is not `"✓"`

- [ ] **Step 1: Write the failing helper test**

```python
def test_unchecked_review_identities_skips_checkmark_rows() -> None:
    from app.collector_review_support import (
        listing_identity,
        unchecked_review_identities,
    )

    frame = pd.DataFrame(
        {
            "marketplace": ["yahoo", "ebay", "buyee"],
            "listing_id": ["1", "2", "3"],
            "recent_change_display": ["✓", "", "✎"],
        }
    )
    pile = [
        listing_identity("yahoo", "1"),
        listing_identity("ebay", "2"),
        listing_identity("buyee", "3"),
    ]
    assert unchecked_review_identities(pile, frame) == {
        listing_identity("ebay", "2"),
        listing_identity("buyee", "3"),
    }
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/python -m pytest tests/test_collector_review_dataset.py::test_unchecked_review_identities_skips_checkmark_rows -v`  
Expected: FAIL import / missing symbol.

- [ ] **Step 3: Implement helper**

```python
def unchecked_review_identities(
    pile: list[str],
    frame: pd.DataFrame,
) -> set[str]:
    """Pile identities whose Status glyph is not ✓."""
    wanted = {str(item) for item in pile}
    if not wanted or frame is None or frame.empty:
        return set()
    if "marketplace" not in frame.columns or "listing_id" not in frame.columns:
        return set()
    glyph_col = (
        "recent_change_display"
        if "recent_change_display" in frame.columns
        else None
    )
    open_ids: set[str] = set()
    for _, row in frame.iterrows():
        identity = listing_identity(row.get("marketplace"), row.get("listing_id"))
        if identity not in wanted:
            continue
        glyph = clean_text(row.get(glyph_col)) if glyph_col else ""
        if glyph != "✓":
            open_ids.add(identity)
    return open_ids
```

- [ ] **Step 4: Wire save path**

After `remember_review_save_patch(...)` (saved row is ✓), build remaining from the **patched** in-memory review frame already used on the page (the same frame the Status column shows — typically the variable in scope after `apply_review_save_patches`). If the editor fragment does not have the full frame, re-read session pile + apply patches to a minimal identity/glyph map stored at pile build time, or pass glyphs from `st.session_state[REVIEW_SAVE_PATCHES_KEY]` merged over the last rendered progress marks. Preferred: extract a small function in `collector_review.py`:

```python
def _remaining_unchecked_after_save(saved_identity: str) -> set[str]:
    pile = [str(item) for item in st.session_state.get("_review_pile_identities") or []]
    frame = st.session_state.get("_review_pile_progress_frame")
    # If progress frame is not stored yet, add storage where the pile is built:
    # st.session_state["_review_pile_progress_frame"] = filtered[
    #     ["marketplace", "listing_id", "recent_change_display"]
    # ].copy()
    if frame is None:
        return {item for item in pile if item != saved_identity}
    patched = apply_review_save_patches(frame)
    remaining = unchecked_review_identities(pile, patched)
    remaining.discard(saved_identity)
    return remaining
```

Where the review pile is assigned to `_review_pile_identities`, also store `_review_pile_progress_frame` with those three columns (copy).

Replace both post-save calls:

```python
remaining = _remaining_unchecked_after_save(identity)
moved = _advance_to_neighbor(identity, remaining=remaining)
```

Update AST tests in `test_collector_review_dataset.py` that currently require the exact substring `_advance_to_neighbor(identity)` after save / mark matched so they accept `remaining=` (e.g. assert `"_advance_to_neighbor(identity"` and `"remaining="` in the save tail).

Add:

```python
def test_save_hop_prefers_unchecked_neighbor_below() -> None:
    from app.collector_review_support import next_open_listing

    pile = ["a:1", "b:2", "c:3"]
    remaining = {"b:2", "c:3"}  # a just got ✓
    assert next_open_listing(pile, "a:1", remaining) == "b:2"
    assert next_open_listing(pile, "c:3", {"a:1"}) == "a:1"
    assert next_open_listing(pile, "b:2", set()) is None
```

- [ ] **Step 5: Run targeted tests**

Run: `.venv/bin/python -m pytest tests/test_collector_review_dataset.py::test_unchecked_review_identities_skips_checkmark_rows tests/test_collector_review_dataset.py::test_save_hop_prefers_unchecked_neighbor_below tests/test_collector_review_dataset.py::test_a_finished_pile_row_opens_the_listing_below tests/test_collector_review_dataset.py::test_mark_matched_does_not_require_discogs -v`  
Expected: PASS

- [ ] **Step 6: Commit**

```bash
git add app/collector_review_support.py app/collector_review.py tests/test_collector_review_dataset.py
git commit -m "$(cat <<'EOF'
Hop after collector save only to pile rows without a checkmark.

EOF
)"
```

---

### Task 4: Defer Discogs auto-search on post-save hop (PCA-3A)

**Files:**
- Modify: `app/collector_review.py` (`_advance_to_neighbor`, `render_identity_shortlist`, Search button handlers)
- Modify: `tests/test_collector_review_dataset.py`
- Test: `tests/test_collector_review_dataset.py`

**Interfaces:**
- Consumes: listing identity string
- Produces: session key `_discogs_defer_until_interact:{identity}`; helpers `defer_discogs_until_interact(identity: str) -> None`, `discogs_deferred(identity: str) -> bool`, `clear_discogs_defer(identity: str) -> None`

- [ ] **Step 1: Write failing AST / unit tests**

```python
def test_post_save_hop_sets_discogs_defer_flag() -> None:
    source = REVIEW.read_text(encoding="utf-8")
    advance = source.split("def _advance_to_neighbor", 1)[1].split("\ndef ", 1)[0]
    assert "defer_discogs_until_interact" in advance


def test_shortlist_skips_ensure_job_while_deferred() -> None:
    source = REVIEW.read_text(encoding="utf-8")
    body = source.split("def render_identity_shortlist", 1)[1].split(
        "\ndef ",
        1,
    )[0]
    assert "discogs_deferred" in body
    assert "_ensure_discogs_job" in body
    # Defer check must appear before ensure in the auto-start block.
    auto = body.split("if not shortlist and st.session_state.get(search_key)", 1)[1]
    assert auto.index("discogs_deferred") < auto.index("_ensure_discogs_job")


def test_search_buttons_clear_discogs_defer() -> None:
    source = REVIEW.read_text(encoding="utf-8")
    body = source.split("def render_identity_shortlist", 1)[1].split(
        "\ndef ",
        1,
    )[0]
    assert body.count("clear_discogs_defer") >= 1
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/bin/python -m pytest tests/test_collector_review_dataset.py::test_post_save_hop_sets_discogs_defer_flag tests/test_collector_review_dataset.py::test_shortlist_skips_ensure_job_while_deferred tests/test_collector_review_dataset.py::test_search_buttons_clear_discogs_defer -v`  
Expected: FAIL assertions.

- [ ] **Step 3: Implement defer helpers and wire them**

```python
def _discogs_defer_key(identity: str) -> str:
    return f"_discogs_defer_until_interact:{clean_text(identity)}"


def defer_discogs_until_interact(identity: str) -> None:
    key = clean_text(identity)
    if key:
        st.session_state[_discogs_defer_key(key)] = True


def discogs_deferred(identity: str) -> bool:
    return bool(st.session_state.get(_discogs_defer_key(identity)))


def clear_discogs_defer(identity: str) -> None:
    st.session_state.pop(_discogs_defer_key(identity), None)
```

In `_advance_to_neighbor`, after successfully choosing `neighbor`, call `defer_discogs_until_interact(neighbor)` and `log_review_save_timing("discogs_autostart", identity=neighbor, deferred=True)`.

In `render_identity_shortlist`, before `_ensure_discogs_job(...)`:

```python
if discogs_deferred(identity):
    st.caption("Discogs search is waiting until you ask for this listing.")
    if st.button("Search this listing", key=f"discogs-search-deferred:{identity}"):
        clear_discogs_defer(identity)
        st.session_state.pop(search_key, None)
        _clear_discogs_job(identity)
        st.rerun()
    return
```

Also call `clear_discogs_defer(identity)` in every existing Search button branch (`discogs-retry`, `discogs-search`, `discogs-search-open`, `discogs-search-filtered`, and force_key paths).

- [ ] **Step 4: Run targeted tests**

Run: `.venv/bin/python -m pytest tests/test_collector_review_dataset.py::test_post_save_hop_sets_discogs_defer_flag tests/test_collector_review_dataset.py::test_shortlist_skips_ensure_job_while_deferred tests/test_collector_review_dataset.py::test_search_buttons_clear_discogs_defer -v`  
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add app/collector_review.py tests/test_collector_review_dataset.py
git commit -m "$(cat <<'EOF'
Defer Discogs auto-search until interaction after save hop.

EOF
)"
```

---

### Task 5: Discogs done must not wipe Review cache (PCA-3B)

**Files:**
- Modify: `app/collector_review.py` (`_poll_discogs_search` ~5368)
- Modify: `tests/test_collector_review_dataset.py`
- Test: `tests/test_collector_review_dataset.py`

**Interfaces:**
- Consumes: `_discogs_job_state`, `_clear_discogs_job`, session `search_key`
- Produces: on `done`, set session search state and narrow rerun **without** `invalidate_review_records()`

- [ ] **Step 1: Write the failing AST test**

```python
def test_discogs_poll_done_does_not_invalidate_review_records() -> None:
    source = REVIEW.read_text(encoding="utf-8")
    body = source.split("def _poll_discogs_search", 1)[1].split("\ndef ", 1)[0]
    assert "invalidate_review_records()" not in body
    assert 'st.rerun(scope="app")' not in body or 'st.rerun(scope="fragment")' in body
```

Prefer asserting:

```python
assert "invalidate_review_records()" not in body
assert 'st.rerun(scope="fragment")' in body
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/python -m pytest tests/test_collector_review_dataset.py::test_discogs_poll_done_does_not_invalidate_review_records -v`  
Expected: FAIL because current body still calls `invalidate_review_records()`.

- [ ] **Step 3: Change poll completion**

Replace the `done` branch:

```python
@st.fragment(run_every="1s")
def _poll_discogs_search(identity: str) -> None:
    """Paint the search line; refresh the shortlist when Discogs returns."""
    state = _discogs_job_state(identity) or "running"
    if state == "running":
        st.caption("Searching Discogs for this sale…")
        return
    if _current_listing_identity() != identity:
        _clear_discogs_job(identity)
        return
    search_key = f"_discogs_live:{identity}"
    if state == "done":
        st.session_state[search_key] = "done"
        log_review_save_timing(
            "discogs_done",
            identity=identity,
            invalidated=False,
        )
    elif state == "rate_limit":
        st.session_state[search_key] = "rate_limit"
    else:
        st.session_state[search_key] = "failed"
    _clear_discogs_job(identity)
    st.rerun(scope="fragment")
```

If `scope="fragment"` does not repaint shortlist candidates in practice, use the smallest working alternative that still **omits** `invalidate_review_records()` (app rerun without cache clear is acceptable as a fallback; document in the commit message if fallback is required).

Confirm `_commit_discogs_choice` still has no `invalidate_review_records()` (existing test).

- [ ] **Step 4: Run targeted tests**

Run: `.venv/bin/python -m pytest tests/test_collector_review_dataset.py::test_discogs_poll_done_does_not_invalidate_review_records tests/test_collector_review_dataset.py::test_a_finished_pile_row_opens_the_listing_below -v`  
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add app/collector_review.py tests/test_collector_review_dataset.py
git commit -m "$(cat <<'EOF'
Stop Discogs search completion from clearing the Review dataset cache.

EOF
)"
```

---

### Task 6: RCA close-out notes + RUNBOOK timing flag (PCA-4)

**Files:**
- Modify: `docs/RUNBOOK.md` (Review / Streamlit section — add one short bullet)
- Modify: `docs/superpowers/specs/2026-12-05-collector-save-hop-perf-design.md` (add “RCA close-out” note with measured numbers once captured, or a placeholder filled during this task’s manual run)

**Interfaces:**
- Consumes: Tasks 1–5 behavior on a local Streamlit Save
- Produces: documented timing sample proving Layer 3 deferred and Layer 4 no longer invalidates

- [ ] **Step 1: Add RUNBOOK one-liner**

Under the Review / local Streamlit ops notes:

```markdown
- Post-save latency RCA: set `AUCTION_REVIEW_SAVE_TIMING=1` before starting Streamlit to print `REVIEW_SAVE_TIMING` lines (`save_db_ms`, `discogs_autostart`, `discogs_done`) on Save/Discogs.
```

- [ ] **Step 2: Manual measurement**

Run Streamlit with timing on, Save one collector row that hops to an unmatched neighbor:

1. Confirm toast includes seller.  
2. Confirm hop lands on a non-✓ row.  
3. Confirm no automatic “Searching Discogs…” on the neighbor.  
4. Click Search; confirm candidates appear without a multi-second full-table blank rebuild.  
5. Paste one timing line set into the spec’s close-out section (even if `save_db_ms` is the only numeric line — note `deferred=True` and `invalidated=False`).

- [ ] **Step 3: Run the full focused suite**

Run: `.venv/bin/python -m pytest tests/test_collector_save_subject.py tests/test_collector_review_dataset.py -q`  
Expected: PASS

- [ ] **Step 4: Commit**

```bash
git add docs/RUNBOOK.md docs/superpowers/specs/2026-12-05-collector-save-hop-perf-design.md
git commit -m "$(cat <<'EOF'
Document Review save timing flag and RCA close-out evidence.

EOF
)"
```

---

## Spec coverage checklist

| Spec requirement | Task |
| --- | --- |
| RCA timing evidence | Task 1, Task 6 |
| PCA-1 seller toast | Task 2 |
| PCA-2 hop to non-✓ | Task 3 |
| PCA-3A defer Discogs on hop | Task 4 |
| PCA-3B no invalidate on Discogs done | Task 5 |
| PCA-4 tests + RUNBOOK | Tasks 1–6 |
| Non-goal: full fragment rewrite | Not scheduled |
| Live refresh may still invalidate | Task 5 leaves it alone |

## Plan self-review

- No TBD/placeholder steps; toast format and defer key names are fixed.
- Existing AST tests that require bare `_advance_to_neighbor(identity)` are explicitly updated in Task 3.
- `collector_save_subject` seller clause must wrap all return paths so lot and matrix cases stay consistent.
- Discogs defer is set only inside `_advance_to_neighbor` success path (post-save and any future caller of advance inherits defer — acceptable; grid selection does not call advance).
