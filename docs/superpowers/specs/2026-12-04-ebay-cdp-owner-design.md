# eBay CDP owner design

Date: 2026-12-04  
Status: approved for implementation

## Problem

The current local eBay refresh path still depends on a Playwright
`storage_state` export (`~/.auction-etl/private/ebay-storage-state.json`).
That file can preserve a good session for a while, but it is not the real
browser session that Akamai scores. Once `_abck` / `bm_*` cookies expire or
the jar falls behind the live browser, refresh replays a dead session and
loops through 403 "orange jacket" error pages.

This is why "export a fresh jar" is only a temporary recovery. The durable fix
is to let refresh attach to the same long-lived headed Chrome profile that a
human uses to clear the challenge.

## Decision

Adopt **Approach 1** as the production path for local eBay acquisition:

- own one long-lived headed Google Chrome profile at
  `profiles/chrome-cdp-facerecords`
- expose that browser over a local DevTools endpoint
- prefer `connect_over_cdp()` for eBay refresh and headed purchase ingest
- keep the storage-state jar only as a compatibility fallback and export aid
- fail closed when neither live CDP nor a healthy jar is available

## Goals

1. Make local eBay completed/sold refresh reuse a persistent real Chrome
   profile instead of minting fresh Playwright contexts from a stale JSON jar.
2. Let the operator solve Akamai or sign-in once in the owned Chrome window and
   keep that recovery alive for later runs.
3. Reuse the same local eBay browser transport across refresh and purchase
   ingest so there is one trusted path instead of separate session models.
4. Preserve the existing local-only safety boundary: no cloud runtime, no
   anonymous worker fallback, no stealth/captcha bypass behavior.

## Non-goals

- No attempt to bypass captcha or bot defenses programmatically.
- No headless eBay acquisition path.
- No Railway or Vercel eBay acquisition.
- No redesign of the structured import format or downstream parser.
- No promise that the storage-state jar alone will stay healthy indefinitely.

## Constraints

- Keep imports at module top level; no inline imports.
- eBay remains **headed Chrome only**.
- Use the existing persistent profile root helpers in
  `auction_etl/browser/profiles.py`.
- Do not remove the high-level local owner socket contract unless all current
  callers are updated in the same change.
- Any fallback path must still fail safely on sign-in redirects, captcha, 403,
  or generic eBay error pages.
- Operator-visible recovery should be simple: set `AUCTION_CHROME_VISIBLE=1`,
  reuse the same profile, clear the challenge, rerun refresh.

## Proposed architecture

### 1. Shared eBay CDP helper module

Create `auction_etl/browser/ebay_cdp.py`, parallel to
`auction_etl/browser/buyee_cdp.py`.

Responsibilities:

- define `AUCTION_EBAY_CDP_URL`
- define the production eBay profile name
  (`chrome-cdp-facerecords` by default)
- resolve the persistent profile directory from `profile_path()`
- connect to an existing browser via `connect_over_cdp()`
- open a browser context in two modes:
  - CDP attach to the persistent owner context when configured
  - compatibility fallback when CDP is not configured

This isolates transport selection from the refresh/purchase logic.

### 2. Persistent headed Chrome owner

Change the local eBay owner so it owns or reuses the persistent
`profiles/chrome-cdp-facerecords` browser instead of launching a fresh,
non-persistent Chrome plus `storage_state`.

Required behavior:

- `scripts/ensure_ebay_owner.py` ensures the profile directory exists and starts
  the owner with the persistent profile path.
- `scripts/run_ebay_owner.py` launches headed Chrome with remote debugging
  enabled on a fixed local port (default `9223`) using the existing profile.
- the owner publishes health metadata including:
  - protocol version
  - pid
  - executable
  - profile dir
  - CDP endpoint URL
  - `headless=false`
  - `cdp=true`
- the owner keeps the existing Unix socket request protocol so callers do not
  need to shell out to Chrome directly.

The owner should hold exactly one persistent browser context and create/close
pages inside it for each acquire request.

### 3. Refresh and ingest transport preference

Teach local eBay callers to prefer the live CDP transport when available.

Affected paths:

- `auction_etl/browser/manager.py`
- `auction_etl/services/purchase_ingest_ebay.py`
- `scripts/acquire_ebay_structured.py` only if it still needs direct browser
  startup outside the owner socket path

Target behavior:

1. If `AUCTION_EBAY_CDP_URL` is configured, attach to the live persistent
   profile with `connect_over_cdp()`.
2. If CDP is not configured but a healthy `storage_state` jar exists, allow the
   compatibility path.
3. If CDP is absent and jar health is stale/unhealthy, fail fast with a message
   telling the operator to bring up the owner or refresh the live session.

### 4. Storage-state becomes secondary

Keep `ebay_context_storage_state()` and jar export support because they still
help in two places:

- bootstrapping/recovering the local owner from a verified browser session
- compatibility for older code paths during the cutover

But the jar is no longer the source of truth for normal local refreshes.

### 5. Operator recovery loop

The intended operator experience becomes:

1. Start or reuse the owner.
2. Run refresh.
3. If blocked, rerun with visible Chrome and clear the challenge in that same
   owned profile.
4. Rerun refresh; the profile should now stay trusted until eBay challenges
   again.

## File map

| Path | Change |
| --- | --- |
| `auction_etl/browser/ebay_cdp.py` | New shared CDP/profile helper for eBay |
| `auction_etl/browser/manager.py` | Prefer eBay CDP transport before jar-based contexts |
| `auction_etl/browser/ebay_owner.py` | Add persistent-profile/CDP metadata helpers as needed |
| `auction_etl/services/purchase_ingest_ebay.py` | Reuse the persistent eBay browser path for purchase history |
| `scripts/run_ebay_owner.py` | Own a persistent headed Chrome profile with remote debugging |
| `scripts/ensure_ebay_owner.py` | Ensure/reuse the CDP owner and validate profile/health |
| `scripts/export_ebay_storage_state.py` | Remains aligned with `profiles/chrome-cdp-facerecords` |
| `tests/test_ebay_owner.py` | Update architecture assertions from "no CDP" to "persistent CDP owner" |
| `tests/test_browser_profile_persistence.py` | Update expectations so manager prefers eBay CDP |
| `tests/unit/browser/test_manager.py` | Extend fallback/jar-health coverage if needed |
| `docs/RUNBOOK.md` | Document the owner-first recovery flow |
| `docs/ENGINEERING.md` | Document eBay as persistent headed CDP Chrome, jar secondary |

## Acceptance criteria

- Local eBay refresh reuses `profiles/chrome-cdp-facerecords` through a live
  headed Chrome session.
- `ensure_ebay_owner.py` can report healthy owner metadata showing
  `cdp=true`.
- Browser-manager eBay contexts prefer `AUCTION_EBAY_CDP_URL` when present.
- Purchase ingest can use the same persistent local eBay browser path.
- A stale jar no longer causes the default local refresh loop when the owner is
  available.
- When neither owner nor healthy jar exists, the system stops quickly with an
  operator-actionable message rather than repeated 403 retries.

## Validation

- Unit tests prove the transport preference and owner architecture.
- Script-level tests assert the owner now uses remote debugging and the
  persistent eBay profile.
- Manual smoke:
  1. start owner
  2. confirm health prints `EBAY_OWNER_CDP=true`
  3. run a one-source eBay refresh
  4. if challenged, solve once in visible Chrome and rerun
  5. confirm later refreshes reuse the recovered session
