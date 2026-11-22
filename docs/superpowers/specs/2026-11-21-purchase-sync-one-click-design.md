# One-click purchase sync (auto-shelf + leftovers review)

**Date:** 2026-11-21  
**Status:** Approved direction (client UX)  
**Depends on:** headed purchase ingest (`2026-11-21-headed-purchase-ingest-design.md`), Buyee PDF billing / collection bill panels (Oct 2026)  
**Supersedes (UX):** headed buttons as the *primary* client path — fetchers remain the engine under a Sync job

## Problem

Headed Buyee/eBay import can paginate and parse, but the collector experience is still operator-grade:

- Watch Chrome / babysit storage-state jars  
- Confirm dozens of rows one-by-one  
- Fetch that does not land on the shelf feels “not imported”

Collectors need **purchase history in and done**, not a scrape workshop.

## Goal

One **Sync purchases** action:

1. Pulls full (then incremental) Buyee + eBay purchase history in the background  
2. **Auto-shelves clear matches** (tracked artists, non-chrome titles, known listing ids)  
3. Leaves only **leftovers** in a short review queue (Add all / Skip all / per-row)  
4. Surfaces auth failures as **Reconnect**, not empty results  

## Non-goals (v1)

- Discogs purchase sync  
- Record City auto-sync (paste remains)  
- Cloud-hosted / multi-machine worker  
- Requiring Discogs identity before auto-shelf  
- Silent shelf writes for non-music / unknown artists  
- Replacing marketplace *sales* refresh  

## Decisions locked

| Decision | Choice |
|---|---|
| Product shape | Approach **A**: background sync + auto-accept + leftovers review |
| Auto vs review | **3**: auto clear matches; queue leftovers only |
| Primary CTA | **Sync purchases** (not “headed import”) |
| First run | Full history backfill; later runs incremental via watermarks |
| Confirm grind | Not required for clear matches |
| Discogs on auto path | Not required in v1 |
| Dry-run default | Off — recovery via Leave out / Remove from shelf |
| Engine | Reuse headed Buyee Delivery `?page=N` + eBay purchase/detail fetchers and existing parsers |

## Client experience

```text
My collection → Sync purchases
  → progress: Buyee 14/14 · eBay page 3 · 40 shelved · 12 need review
  → clear matches already on shelf (Collected + bill fields when present)
  → Needs review: Add all / Skip all / open one
  → auth wall on a channel → Reconnect Buyee|eBay → resume watermark
```

- Streamlit tab need not stay focused; job is durable.  
- Advanced “full re-read” stays optional; default is incremental.  
- File/PDF drop remains a one-off fallback.

## Architecture

```text
[My collection] Sync purchases
        │
        ▼
 purchase_sync_job (Postgres; mirror ops.refresh_job pattern)
        │
        ▼
 local purchase-sync worker (same machine; Chrome off-screen)
        ├─ Buyee: Delivery ?page=N → pdfoutput/K… → PDF parsers
        └─ eBay: purchase pages → order details → eBay parsers
        │
        ▼
 classify(ParsedPurchase)
        ├─ clear match → save_owned_copy + bill (idempotent)
        └─ leftover → durable review queue
        │
        ▼
 UI: job progress · review queue when leftovers remain
```

**Reuse**

- `fetch_buyee_packages_headed` / `fetch_ebay_purchases_headed` (or worker-equivalent context)  
- `collection_import` parsers + bill attach  
- `save_owned_copy` / bill writers used by today’s Confirm path  
- Account-scoped watermarks + dismissed package/order ids  
- Local worker spawn pattern from marketplace refresh (`enqueue_refresh_via_local_worker`)

**New**

- `purchase_sync_job` (+ channel/event rows as needed)  
- purchase-sync worker entrypoint  
- Classifier (`auto_shelf` | `review` | `skip`)  
- Auto-shelf apply path  
- Durable review queue (may evolve today’s pending JSON into warehouse-backed)  
- Sync UI: progress, review, Reconnect  

## Classifier

| Outcome | Rules |
|---|---|
| **Auto-shelf** | Source Buyee or eBay; not chrome/non-music (`listing_title_is_chrome` / `owned_copy_shows_on_shelf`); artist matches a **tracked artist** *or* listing id already on shelf for bill attach; not dismissed; not already owned for that external id |
| **Review** | Artist unclear / not tracked; junk or ambiguous title; incomplete parse (no paid amount / no listing id); cases where package allocation needs a human look |
| **Skip** | Already on shelf for that external id; dismissed package/order; Buyee package not yet billable/shipped |

**Auto-shelf write:** same semantics as Confirm — owned copy + bill lines when shipping/tax/fees were parsed. Discogs fill remains a separate shelf action.

**Review UI:** Add all / Skip all / per-row; Skip may **Dismiss** so the next sync does not requeue.

## Auth and errors

| Failure | Behavior |
|---|---|
| Sign-in wall | Channel → `auth_required`; other channel continues; UI **Reconnect**; resume from watermark |
| One PDF/order fails | Record failure; continue siblings |
| Worker crash | Job failed; Sync again resumes watermarks |
| Nothing new | “Up to date” |

Sessions: Buyee owner profile/CDP; eBay storage-state jar or owner. Reconnect is in-product; CLI jar export is not the normal client path.

## Idempotency

- Per-account ingested Buyee `K…`, eBay order ids, and listing/external ids already on shelf  
- Default Sync skips unchanged; advanced full re-read optional  
- Auto-shelf and review queue must not duplicate copies on rerun  

## Testing

- Unit: classifier fixtures (tracked hit → auto; chrome title → skip/review; unknown artist → review; already owned → skip)  
- Unit: job state transitions + watermark resume  
- Integration/smoke: Sync with fixture HTML/PDFs applies auto-shelf without Streamlit session  
- Manual: reconnect path when eBay jar is cold  

## Docs

- RUNBOOK: Sync purchases, Reconnect, watermarks  
- README My collection: Sync primary; drop fallback  
- Note relation to headed ingest design: engine kept, UX replaced  

## Implementation order

1. Classifier + auto-shelf vs review (prove on existing Buyee pending / fixtures → shelf)  
2. `purchase_sync_job` + local worker calling existing fetchers  
3. Sync purchases UI + progress + review screen  
4. Reconnect / `auth_required`  
5. Incremental watermarks polish + RUNBOOK  

## Open follow-ups (not blocking v1)

- Discogs purchases as a third sync channel  
- Stronger artist match (Discogs assist) before auto-shelf  
- Preview/dry-run toggle for cautious collectors  
