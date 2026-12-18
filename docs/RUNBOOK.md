# Auction ETL — runbook (incidents & fixes)

Operational memory for bugs we have already hit. When something fails again,
match the symptom here before inventing a new path.

See also [`ENGINEERING.md`](ENGINEERING.md).

---

## Marketplace refresh

### FX job exits status 1: expected N fx_rates; found N−2

- **Symptom:** `update_auction_fx` fails verification after refresh.
- **Cause:** Collection / stub rows with null currency skipped rate application but were still counted in the expected total.
- **Fix:** Apply rates only where currency is present; keep expected/found aligned. Do not invent FX for null currency stubs.

### Buyee “missed” recent closed auctions

- **Symptom:** Watchlist shows closed items; warehouse / completeness looks empty for them.
- **Cause:** First ingest got `detail_status=error` (WAF/HTTPS challenge); later “new-only” passes skipped them; completeness hid null `ended_at`.
- **Fix:** Confirm identities exist on `warehouse.auction`; re-run detail via headed owner for WAF ids; do not treat detail failure as “never ingested.”

### Buyee detail crawl: all AWS_WAF_CHALLENGE

- **Symptom:** HTTPS detail crawl fails every listing; refresh continues with browser fallback.
- **Cause:** Buyee returned JavaScript verification HTML instead of the item.
- **Fix:** Expected path — headed Buyee owner (`run_buyee_owner_job.py crawl_live_details`). Do not enable headless. If owner auth is stale, re-verify storage state.
- **Latency:** Measured headed fallback ~16s p50 / ~27s p100 inter-arrival per listing; ~6.5 min for 23 listings. Prefer `--skip-buyee-detail` on routine multisource refresh.

### Buyee fails whole refresh under `--skip-buyee-detail` (2026-11-20)

- **Symptom:** UI shows Buyee “Marketplace execution failed”, 13 new / 0 processed; eBay/Gripsweat/Yahoo never run. Log: `AWS_WAF_CHALLENGE` × N then `Skipping Buyee WAF browser detail fallback` then `RuntimeError: Buyee HTTPS detail crawler failed without a classified WAF fallback candidate.`
- **Cause:** Watchlist identities upserted fine; HTTPS detail hit WAF; `--skip-buyee-detail` skipped headed fallback but the runner still treated detail status ≠ 0 as a hard stop.
- **Fix:** With `--skip-buyee-detail`, skip HTTPS detail + WAF fallback entirely after identity sync (degraded, not failed) so later marketplaces still run. Identities already in `warehouse.auction`; detail remains optional enrichment.

### Refresh shows Failed after “Refresh completed” / doctor PASS (2026-12-13)

- **Symptom:** Marketplaces mostly green (Buyee new rows, eBay/Gripsweat/Yahoo done; フリマ may be rate-limited orange), log prints `Refresh completed` + doctor PASS + backup, then UI **Failed** with `Canonical marketplace runner failed with status 1` and `ERROR: Tracked repository content changed during source refresh.`
- **Cause:** Multisource round hashed `git diff HEAD` before/after. Editing tracked files during a long local refresh (or any dirty worktree drift) made the hashes differ and hard-failed the parent after successful ingest.
- **Fix:** Treat tracked-hash drift as a **WARNING** only; keep `tracked_hash_before/after` in the result JSON. Do not fail the round. Restart the local refresh worker so the next job picks up the change.

### Buyee zero watchlist links abort refresh (2026-12-13)

- **Symptom:** UI “Latest refresh · Failed”, only Buyee red; eBay/Gripsweat/Yahoo “not run”. Log: `BuyeeHttpCrawlError: Buyee authenticated watchlist contained zero auction links.` Evidence HTML is AWS WAF challenge.
- **Cause:** Cookie-only HTTPS hit AWS WAF (`HTTP 202` challenge / expired `aws-waf-token`) and was misread as an empty authenticated closed watchlist. Active “Non end” items are unrelated — comps crawl `/myorders/watchlist/closed` only.
- **Fix:** Soft-fail so later marketplaces continue. Prefer recovery: headed Buyee owner `verify_closed_watchlist --skip-http-preflight` rewrites storage state (fresh WAF token), then HTTPS crawl/owner `crawl_closed_watchlist` can succeed. Refresh now auto-recovers ACCESS_BLOCKED via that owner path before marking Buyee unavailable.

### Refresh UI shows 3 of 5 / Yahoo grey while warehouse grew (2026-11-20)

- **Symptom:** “Completed with issues”, Marketplaces updated 3 of 5; Yahoo Auctions / フリマ stay waiting with 0 new. Log still has `Yahoo JP yahoo_auction state=done new=…` and warehouse counts rise.
- **Cause:** (1) `ops.refresh_marketplace_ordinal_check` still required `ordinal BETWEEN 1 AND 3`, so job create never inserted Yahoo rows. (2) Worker `SOURCE_NAMES` / `\S+` source parser did not map `Yahoo Auctions` / `Yahoo フリマ` into durable marketplace updates.
- **Fix:** Migration `e8f3c1a0b7d2` raises ordinal ceiling to 5 and allows `rate_limited`. Worker maps Yahoo display names and accepts spaced source tokens. Restart Streamlit + local refresh worker after migrate so new jobs insert all five planned sources.

### Yahoo フリマ detail HTTP 429 / sticky rate limit

- **Symptom:** Flea item pages return 429 after a short burst; search pages still 200. Refresh UI sticks on Yahoo フリマ “Looking for new sales…” for many minutes.
- **Cause:** Host rate limit on `paypayfleamarket.yahoo.co.jp` item URLs. Refresh was also running opaque-seller **detail** enrich after search, which sleeps 10→80s on each 429 and looked hung.
- **Fix:** Production refresh is **search-only** for フリマ (`seller_enrich_skipped`). Do not re-enable flea detail crawl/enrich in the refresh path. Soft-fail search 429 as `rate_limited`; keep novelty watermark. Auction detail HTTPS remains OK (~1.5s p50). Offline drain: `enrich_all_opaque_yahoo_fleamarket_sellers`.

### Yahoo auction∩fleamarket duplicate listing ids

- **Symptom:** Same numeric id appears twice in Review (auction + fleamarket).
- **Cause:** Both Yahoo surfaces can share an id for the same lot.
- **Fix:** Ingest skips flea ids already on auction; Review `drop_overlapping_yahoo_jp_rows` keeps auction. One-shot cleanup: delete fleamarket warehouse rows whose `listing_id` exists on `yahoo_auction`.

### Refresh UI shows “3 of 3” / missing Yahoo progress

- **Symptom:** Latest Auction Refresh chart or progress omits Yahoo Auctions / フリマ even though the job ran them.
- **Cause:** UI planned sources lagged behind runner sources.
- **Fix:** Planned sources must include `yahoo_auction` and `yahoo_fleamarket`; chart series are built dynamically from present marketplace columns.

### Full refresh ~23 minutes / Yahoo not the culprit

- **Symptom:** Five-marketplace refresh wall clock ~20–25 minutes.
- **Cause:** Buyee WAF headed detail + post-pass features/reclassify/FX/doctor dominate; Yahoo novelty is seconds. Gripsweat pagination can also walk deep history when the newest probe page is not fully known.
- **Fix:** Default `--skip-buyee-detail` from UI multisource; keep `--lookback-days 3` (PostgreSQL `max(sold_at|ended_at) - N`) so Gripsweat/Yahoo stop at the daily floor instead of 2014. See [`superpowers/specs/2026-11-19-performance-percentiles.md`](superpowers/specs/2026-11-19-performance-percentiles.md).

### Gripsweat refresh walks back to 2014

- **Symptom:** Pagination audit keeps loading old archive pages; warehouse `sold_at` spans a decade.
- **Cause:** Newest-first crawl continues while “new” IDs still appear on older pages; no date floor.
- **Fix:** Refresh passes `--min-sold-at` from `refresh_lookback.gripsweat_sold_cutoff` (default 3 days before `max(sold_at)`). Do not disable lookback for daily runs; use a larger `--lookback-days` only for intentional backfill.

### eBay later pages HTTP 403 / Akamai

- **Symptom:** Page 1 sold results OK; pagination dies.
- **Fix:** Keep page-1 results; reuse the persistent headed CDP owner rooted at `profiles/chrome-cdp-facerecords`; do **not** homepage-warmup before sold search. `storage_state` is secondary fallback state, not the primary recovery path.

### eBay sold-search HTTP 403 while homepage works (2026-11-20 / 2026-11-22 / 2026-12-04)

- **Symptom:** Refresh marks eBay unavailable / “programmatic access is blocked”. Log: `access_continue/access_stop status=403 listing_count=0` on `/sch/…&LH_Sold=1&LH_Complete=1`. Block screenshot often shows the orange-jacket Error Page, not a CAPTCHA interstitial. Crawl may print `AUCTION_BROWSER_EBAY_STATE_STALE … missing_critical=_abck,…`.
- **Cause (updated):** The persistent headed Google Chrome CDP owner is absent, stale, signed out, or blocked by Akamai. The storage-state jar is secondary and cannot repair a challenged owned profile.
- **Fix:** Follow the owner-first recovery below. Do not homepage-warmup before sold search, repeatedly rotate jars, or enable headless.

### eBay owner unavailable, stale, or challenged

- **Cause:** The persistent headed Google Chrome CDP owner rooted at `profiles/chrome-cdp-facerecords` is absent, stale, signed out, or blocked by an Akamai challenge. The Playwright `storage_state` jar is secondary; repeatedly rotating it does not repair a challenged owned profile.
- **Daily refresh:** `run_latest_auction_refresh.py` runs `scripts/ensure_ebay_owner.py` before the tracked-artist crawl (same pattern as Buyee). A blank `about:blank` Chrome window after ensure is expected until crawl attaches. On a **successful** refresh (no `authentication_required`), owners are shut down so blank Chrome windows do not linger; the next refresh starts them again via ensure. If sign-in is still needed, owners stay open for the collector.
- **Owner-first recovery:** Ensure or reuse the background owner:

```bash
.venv/bin/python scripts/ensure_ebay_owner.py \
  --storage-state ~/.auction-etl/private/ebay-storage-state.json \
  --background
```

The command above reports `EBAY_OWNER=started` or `EBAY_OWNER=reused` and
`EBAY_OWNER_CDP=true`. If acquisition is blocked and this owner is
off-desktop, do not merely set `AUCTION_CHROME_VISIBLE=1`: ensure would reuse
the same process without repositioning Chrome. Gracefully shut it down through
the existing owner protocol, wait for that PID to exit, and restart visibly:

```bash
.venv/bin/python - <<'PY'
import os
import time
from pathlib import Path

from auction_etl.browser.ebay_owner import health, request

socket_path = Path.home() / ".auction-etl/runtime/ebay-owner/owner.sock"
metadata = health(socket_path=socket_path, timeout_seconds=2.0)
owner_pid = int(metadata["pid"])
request("shutdown", socket_path=socket_path, timeout_seconds=5.0)

deadline = time.monotonic() + 30.0
while time.monotonic() < deadline:
    try:
        os.kill(owner_pid, 0)
    except ProcessLookupError:
        break
    time.sleep(0.1)
else:
    raise SystemExit(f"eBay owner PID {owner_pid} did not exit.")
PY

AUCTION_CHROME_VISIBLE=1 .venv/bin/python scripts/ensure_ebay_owner.py \
  --storage-state ~/.auction-etl/private/ebay-storage-state.json \
  --background
```

The visible restart must report `EBAY_OWNER=started` and
`EBAY_OWNER_CDP=true`. Clear the challenge or sign in inside that owned Chrome
profile, then rerun the background ensure command and refresh. Do not
repeatedly rotate jars, homepage-warmup before sold search, enable headless, or
start a second owner against the same profile.

### eBay / Buyee Chrome steals focus (“orange jacket” tabs)

- **Symptom:** During refresh, Chrome jumps to the front; sold cards / jackets flash; UI feels unusable.
- **Cause:** Owners launch headed Chrome at `--window-position=80,80` (on-desktop). True headless is blocked by the sites.
- **Fix:** Default off-desktop window placement; set `AUCTION_CHROME_VISIBLE=1` only when you need to watch the scrape. Never “fix” with `headless=True`.

### eBay purchase Import stuck on passkey (2026-11-22)

- **Symptom:** Headed **Import eBay** opens Chrome on `signin.ebay.com` with **Sign in with a passkey**; passkey never completes; import times out or the page closes.
- **Cause:** Playwright’s Chrome does not share the collector’s passkey vault. An older wait loop also **re-navigated** to purchase history every few seconds, which cancelled passkey/password mid-entry. Default off-desktop window placement can hide the form.
- **Fix (code):** Purchase ingest reuses the live persistent eBay CDP owner first. Its headed fallback launches on-screen (`--window-position=80,80`), disables WebAuthn, **does not reload** during the sign-in wait, and nudges **Need help → Use password instead**. Wait is up to ~10 minutes. After a successful fallback sign-in, the secondary storage-state jar is refreshed at `~/.auction-etl/private/ebay-storage-state.json`.
- **Operator:** Prefer **password**, not passkey, in that Chrome window. If it still fails, sign in with password once, confirm `/mye/myebay/purchase` loads, then run **Import eBay** again.

### Refresh lock / another refresh already running

- **Symptom:** New refresh refuses to start.
- **Fix:** Check `logs/latest-refresh/runs/*/refresh.lock` and `ops.refresh_job` state; do not start a second owner against the same profile blindly.

---

## Discogs / identity

### Fill too slow for many Momoe (same catalog) copies

- **Symptom:** Each copy pays `get_release` latency.
- **Fix:** Prefer owned unique pressing; after “Use this”, `propagate_catalog_identity_to_siblings` / **Fill same catalogs** (no HTTP when pressing known; one search per leftover catalog).

### Artist chart split: `nan`, 山口百恵, Momoe Yamaguchi, slash credits

- **Symptom:** Acquisition “By artist” looks broken.
- **Cause:** Raw `artist_name`; `str(nan)=="nan"`.
- **Fix:** `canonical_artist_display` / `collection_artist_label` folds aliases; unknown section does not override a known name.

### Theresa Teng vs Teresa Teng

- **Fix:** Add spelling to `_ARTIST_EQUIVALENCE_GROUPS`.

---

## My collection / bills

### Buyee tax / 110% hammers

- **Rule:** Item prices stay as printed 110% hammers; Japanese consumption tax is tax-inclusive (10/110). Do not invent Buyee `paid_on` without bill evidence.

### Record form “broken” / missing bulk lot

- **Fix:** Review-style media labels including bulk lots + mix counts; Discogs off for lots; disc count restored (1 = single sleeve, 2 = gatefold/double, …).

### `_single_bill_pressing() got unexpected keyword argument 'owned_choices'`

- **Fix:** Implement owned unique pressing preference in the bill matcher (TDD).

### Streamlit ImportError after editing services

- **Symptom:** `cannot import name 'canonical_artist_display'` during `importlib.reload(collection_acquisition)`.
- **Cause:** Acquisition reloaded before `discogs_identity`.
- **Fix:** Reload identity/fill before acquisition; mtime-gate reloads so everyday clicks do not reload at all.

### Save banner shows `buyee:j…` / listing id

- **Fix:** Catalog / matrix first in `_shelf_copy_label` / `_record_label`; prefer `manual_catalog_number`.

### Yellow warning / do not add until ready

- **Rule:** Do not add a lot until anatomy/billing gates clear; do not invent paid-on.

---

## Streamlit UI sluggishness

| # | Cause | Mitigation |
| --- | --- | --- |
| 1 | `importlib.reload` every run | Mtime-only reload helper |
| 2 | Fat Review query + 30s cache | Longer TTL; clear on write |
| 3 | AgGrid remount every interaction | Stable key until data write |
| 4 | Nested / reflexive `st.rerun()` | One rerun per intentional save |
| 5 | Headed Chrome on primary desktop during scrape | Off-desktop Chrome; refresh outside UI process |
| 6 | Post-save Discogs auto-search + `load_records` wipe | Defer Discogs until Search; Discogs done must not `invalidate_review_records` |

- Post-save latency RCA: set `AUCTION_REVIEW_SAVE_TIMING=1` before starting Streamlit to print `REVIEW_SAVE_TIMING` lines (`save_db_ms`, `post_save_rerun`, `discogs_autostart`, `discogs_done`) on Save/Discogs.

---

## Same listing / OBO reminders

- Duplicate eBay+Gripsweat → show eBay row; Gripsweat USD for OBO when eBay only has the ask.
- Same album **title** ≠ same warehouse row; same **listing id** does.
- Same **catalog** on the shelf → share Discogs identity; grades stay per copy.

---

## React dual-run cutover (port 8501)

Before enabling the Vite+FastAPI TLS proxy on **8501** (Streamlit on **8502**), snapshot the warehouse. Checklist and Neon notes: [REACT_DUAL_RUN_BACKUP.md](REACT_DUAL_RUN_BACKUP.md). Default local start uses React dual-run when the scaffold is present; set `AUCTION_UI_MODE=streamlit` to force legacy Streamlit-on-8501.

## Safe commands

```bash
# Snapshot before proxy cutover (required once per cutover session)
./scripts/backup-auction-warehouse.sh

# UI + local warehouse (creates Colima/db if missing; restores latest dump if empty)
./scripts/start-local.sh

# Safe restart: backup first (when DB is up), then restart watcher + UI
./scripts/restart-local.sh

# Full refresh (local only)
DATABASE_URL='postgresql+psycopg://auction:auction@127.0.0.1:5544/auction_warehouse' \
  .venv/bin/python scripts/run_latest_auction_refresh.py

# Watch scrape Chrome on-screen (debug only)
AUCTION_CHROME_VISIBLE=1  # then ensure_*_owner / refresh

# Backup only (RP-style: .dump + .sql.gz + metadata TSVs; newest-only retention)
./scripts/backup-auction-warehouse.sh

# Post-restore ANALYZE / GUC snapshot
./scripts/enforce-local-warehouse-tuning.sh
```

`restart-local.sh` refuses to skip the backup while Postgres answers on `:5544`, unless you explicitly set `SKIP_BACKUP=1` (emergency only).

### Colima wipe / empty warehouse

If the Colima profile or `auction-etl-db-1` volume is gone, `./scripts/start-local.sh` recreates Colima + the db container and **must** restore `output/backups/auction-warehouse-*/5544-auction_warehouse.dump` (latest). Empty warehouse is never accepted. Keep at least one dump under `output/backups/` before deleting Colima.

Successful marketplace refresh and new My collection shelf copies also trigger a best-effort backup (debounced); only the newest backup folder is kept.

### My collection — headed purchase fold-in (Design D)

On **My collection → Bring in purchases**, fold sources in this order (each **Sync purchases** after import, or one Sync at the end):

1. **Import eBay** (headed) — live persistent CDP owner → `/mye/myebay/purchase`; the storage-state jar is secondary fallback state. If eBay asks to sign in, use **password** (not passkey); see *eBay purchase Import stuck on passkey* above.
2. **Import Buyee** (headed, CDP profile) — Delivery pages `?page=N`, package PDFs `https://buyee.jp/mybaggages/pdfoutput/{K…}?lang=default`.
3. **Record City JP** — paste/OCR the three bulk invoices (typed/PDF); not image-matched to Discogs.
4. **Sync purchases** — auto-shelves clear matches; leftovers stay in the confirm queue.
5. **Leave out** / **Leave out all pending** — drop unrelated/junk rows (eBay UI chrome like “Listing is easy…”, “View seller’s other items”) without writing the shelf.
6. **Dismiss package** / **Dismiss eBay order** — skip those ids on later headed runs (`~/.auction-etl/runtime/purchase-ingest/`).
7. File/PDF drop remains the fallback.

**Shelf count sanity:** one fold-in is **not** three full re-uploads. Count **eBay + Buyee + Record City** only for purchase-history fold-in. **Gripsweat “purchased” rows are not Gripsweat checkouts** — they are usually the same eBay listing tracked via the Gripsweat scrape (same day/title as an eBay order). eBay history can also shelve **both** an item id and an order-shaped id for one checkout (order total vs item price); dedupe before trusting the raw 100+ eBay row count. Export checklists live under `output/purchase-tallies/` (`UNIQUE-PURCHASES.json`, `*.tsv`). Regenerate with `.venv/bin/python scripts/export_purchase_tallies.py` — rows include **item + shipping + tax + fees** (My collection bill schema) and **USD** conversions. If the confirm queue shows eBay chrome titles (“Listing is easy…”), **Leave out** — do not Add. After Discogs **Fill same catalogs & titles**, leftovers (promo/ties, junk catalogs like `CBS/SONY`) stay for operator pick.

### eBay purchase fold-in chrome / wrong titles & sellers (2026-11-22)

Why the first eBay from-0 import looked broken (gift titles, empty/`protections` sellers, “Cancel editing note …”, inflated counts):

- **Cancel editing note:** Order-detail SPA puts a UI affordance in front of the real listing title. Strip that prefix before shelving/tallies.
- **“Black Vinyl … 12in Gift” phantoms:** History + detail pages embed a sticky **More like this** / recommendation promo (`10亿个掌声` / `12in Gift`). Old `_order_title` picked the longest CJK line, so dozens of real orders inherited that promo title. **Fix:** prefer Sold-by card title; drop promo titles; when merging history gaps, do not add a history twin for an order already covered by details.
- **Seller `protections` / `99.4` / `with` / empty:** `_SELLER` matched app chrome (“Seller protections…”) and recommendation feedback lines (“Seller 99.4% positive”, “Seller with 100% positive feedback”) instead of **Sold by** / `Sold by\\nusername`. **Fix:** only trust Sold-by usernames; reject feedback/% chrome.
- **Carousel inflation:** Order-detail HTML includes dozens of similar-item `/itm/` links. Parsing the whole page treated recommendations as extra purchases (200+ rows, mostly junk). **Fix:** trim detail pages at “Compare with similar items” / “Seller N% positive” before parse; prefer the order-detail parser for `Time placed` / `Item info` pages.
- **Mojibake detail titles:** Some detail titles arrive as mixed-script garble; keep detail amounts/sellers but fall back to the history card title when the detail title looks corrupted.
- **Operator:** Wipe eBay owned/bills for the account, re-run headed **Import eBay** (password path if jar expired), **Sync purchases**, then `scripts/export_purchase_tallies.py`. Expect gift/cancel/empty-seller counts of **0** in the export verdict.

### Purchase tallies omit shipping/tax (use landed cost)

- **Symptom:** `UNIQUE-PURCHASES.json` only showed `paid_amount` (item/hammer), so totals understated vs My collection.
- **Fix:** Export joins `collection_bill_line` / `collection_bill` and writes `item_amount`, `shipping_amount`, `tax_amount`, `fee_amount`, `purchase_total`, plus `*_usd` (printed bill USD rate when present, else Frankfurter/ECB). `paid_amount` remains the item hammer for compatibility.

### “line sum … does not match grand total” on eBay confirm queue

- **Symptom:** Yellow warning `line sum 572.73 USD does not match grand total 51.81 USD` above a pile of junk titles (“Listing is easy…”, “Step completed…”, toys, order ids) while adding eBay purchases.
- **Cause:** `lot_tally` is a **Buyee** package sanity check (sum of hammers + fees + intl + customs vs printed grand). The confirm UI ran it on **all** pending rows and compared that sum to the first eBay `package_total` it saw. Unrelated leftovers (carousel chrome / non-music) inflated the line sum. Buyee wording (“customs”, “10% consumption tax”) also showed on eBay by mistake.
- **Fix:** Run lot captions/`lot_tally` only for Buyee, grouped by order. Treat “Listing is easy…”, “Step completed…”, bare order ids, OCR-garble titles, and obvious toys as left-out. **Leave out** any remaining junk; do not Add.

### My collection shelf columns skewed (Tax under Intl, Landed under Fees)

- **Symptom:** Cover/Artist/Record look fine, but money headers no longer match cells — eBay tax (~6.25%) sits under **Intl**, landed under **Fees**, paid-on under **Landed**. Cover thumbnails must stay.
- **Cause:** `buyee_package_display_lines(..., package_shipping=, package_tax=)` ran for every marketplace. eBay order `shipping_total` / `tax_total` were labeled **International** / **Customs**, which opened Domestic/Intl columns on an eBay shelf and shifted Tax/Fees/Landed.
- **Fix:** Only Buyee rows build Domestic/Intl/fee split lines. eBay/Discogs show Item / Shipping / Tax / Fees(—) / Landed. Fees stay Buyee-only (plan/service/clearance). Tax stays sales tax on eBay/Discogs or Buyee customs / 10% tax-inclusive hammer when present.

Never point Vercel/Railway at `127.0.0.1:5544`.
