# Auction ETL

> **Name:** Auction ETL. Collector Ledger was the earlier hosted deployment. That deployment is retired. The repository and Python package stay `auction-etl` / `auction_etl`.
>
> **Current runtime authority:** local PostgreSQL at 127.0.0.1:5544/auction_warehouse. Vercel and Railway are non-data cloud shells and must not be pointed at the local database. Neon is retained only until a separate deletion gate. See [docs/LOCAL_AUTHORITY_CUTOVER.md](docs/LOCAL_AUTHORITY_CUTOVER.md).

Auction ETL is the local workspace for **one collector** reviewing completed sales of records, CDs, cassettes, and paper. The live comps come from four places:

| Source | What it is for this collector |
| --- | --- |
| Yahoo Auctions | Public closed Japan auctions (`marketplace=yahoo_auction`). Prices are JPY. |
| Yahoo フリマ | Public closed Japan flea sales (`marketplace=yahoo_fleamarket`). Prices are JPY. Search-only ingest (detail pages 429 under burst). |
| eBay | Completed and sold listings for the artists being tracked. The card shows that listing's own currency. |
| Gripsweat | An archive of the same kind of sale. When it is the same eBay item, its USD amount is the official sold price. |

**Buyee** remains a legacy Japan path (closed watchlist / bills). Japan comps for Review now prefer Yahoo Auctions + フリマ (Approach A). Same Yahoo listing id on both Yahoo surfaces collapses to **auction wins**.

There is no outside client list. Sign-in only identifies the collector. The warehouse stays on this machine.

The local loop is that one collector's **Yahoo Auctions, Yahoo フリマ, eBay, and Gripsweat** sales in PostgreSQL at `127.0.0.1:5544/auction_warehouse`, with Collector Review on HTTPS `localhost:8501` (React SPA + FastAPI by default; Streamlit available as dual-run sidecar). eBay is acquired from a persistent browser profile; Yahoo JP from public HTTPS + `__NEXT_DATA__` novelty ingest; Gripsweat from probe/import; Buyee from the headed owner when explicitly enabled. GitHub is the source boundary. Vercel and Railway must not point at the local database.

## Requirements

- Python **3.11+** and this repository's `.venv` (install with `uv sync` or `pip install -e ".[dev]"`).
- Local PostgreSQL **`127.0.0.1:5544/auction_warehouse`**, user `auction`.
- `DATABASE_URL='postgresql+psycopg://auction:auction@127.0.0.1:5544/auction_warehouse'`
- Collector Review: `AUCTION_ENV=development` on **HTTPS** `localhost:8501` with local TLS certs. Yahoo redirect URI is `https://localhost:8501/oauth2callback`.
- Playwright persistent profiles: `profiles/chrome-cdp-facerecords` for the headed eBay Chrome CDP owner; `profiles/buyee` for the headed Buyee owner. `profiles/facerecords` is leftover Playwright state and is not the live eBay owner.
- Google Chrome (`/Applications/Google Chrome.app`). Headed Chrome is required for eBay and Buyee. Do not switch those owners to headless Chromium.
- Do not attach Vercel, Railway, or Neon to this loopback database.

## New user: working operations

A new collector on this Mac needs the local warehouse, Collector Review on HTTPS, Yahoo login, Discogs keys, and the headed Chrome owners. Follow this order once:

1. Install Homebrew tools and keep Colima as Docker, with Kubernetes off:

```bash
brew install caddy mkcert colima uv
colima start --cpu 4 --memory 4 --disk 60
```

2. Install the app and Playwright's Chrome channel from the repository:

```bash
cd ~/auction-etl
uv sync
uv run playwright install chrome
```

3. Copy the local env and secrets. Fill Yahoo OIDC and Discogs values in the gitignored files. Never commit `.streamlit/secrets.toml` or `.env.auction-etl.private`.

```bash
cp .env.auction-etl.example .env.auction-etl.private
cp .streamlit/secrets.toml.example .streamlit/secrets.toml
```

Local Yahoo redirect URI must stay `https://localhost:8501/oauth2callback` in both the Yahoo Developer app and `[auth] redirect_uri`. Discogs identity fill uses `[discogs] key` and `[discogs] secret`, or env `DISCOGS_KEY` / `DISCOGS_SECRET` / `DISCOGS_TOKEN`.

4. Create the local TLS certs Caddy uses:

```bash
mkdir -p .streamlit/certs
mkcert -install
mkcert \
  -cert-file .streamlit/certs/localhost.pem \
  -key-file .streamlit/certs/localhost-key.pem \
  localhost 127.0.0.1 ::1
```

5. Start the warehouse and Collector Review:

```bash
./scripts/start-local.sh
```

Keep `https://localhost:8501` after Cursor quits with `./scripts/install_web_api_launchagent.sh`. Confirm HTTP/2:

```bash
curl -sk --http2 -D - -o /dev/null https://127.0.0.1:8501/api/health
```

The response must be `HTTP/2 200`, `via: 2.0 Caddy`, and `server: hypercorn-h2`. `curl -sk --http1.1` must return `HTTP/1.1 200`. Homebrew `curl -sk --http3-only` must return `HTTP/3 200`. Do not start Streamlit TLS on port 8501. That would take the Yahoo callback away from Caddy.

6. Sign in at `https://localhost:8501` with Yahoo. In development, the local warehouse is attached to that account after login.

7. Sign in to eBay in the headed owner profile before the first sold-search refresh. Use the **password**, not a passkey: Playwright's Chrome does not share this Mac's passkey vault.

```bash
AUCTION_CHROME_VISIBLE=1 .venv/bin/python scripts/ensure_ebay_owner.py \
  --storage-state ~/.auction-etl/private/ebay-storage-state.json \
  --background
```

That opens Google Chrome on `profiles/chrome-cdp-facerecords`. Sign in, confirm a sold search loads, then leave the profile in place. Later refreshes start the owner off-desktop. If Akamai challenges the owner, shut it down through the owner socket, wait for that PID to exit, and restart with `AUCTION_CHROME_VISIBLE=1`. The exact recovery sequence is in [docs/RUNBOOK.md](docs/RUNBOOK.md) and [docs/ENGINEERING.md](docs/ENGINEERING.md). Do not homepage-warmup, rotate jars, or enable headless.

8. If you use Buyee, sign in once in the headed Buyee owner on `profiles/buyee`:

```bash
AUCTION_CHROME_VISIBLE=1 .venv/bin/python scripts/ensure_buyee_owner.py
```

9. Add or enable artists in Collector Review, then start a refresh. Japan comps come from public Yahoo HTTPS. eBay comes from the headed Chrome owner. Gripsweat is HTTP probe/import and does not need a Chrome owner.

HTTP/1.1, HTTP/2, and HTTP/3 on this Mac need Caddy, Hypercorn, the mkcert files, and `Caddyfile` speaking `h2c://127.0.0.1:8503`. Live `:8501` serves HTTP/1.1 and HTTP/2 on loopback TCP and HTTP/3 on loopback UDP. Docker Review `:8521` stays HTTP/2 because Colima's SSH port forwarder does not carry Docker UDP to the Mac. Redis and Lua are not part of this runtime.

## Local runtime and measured limits

Collector Review is Caddy on `127.0.0.1:8501` in front of Hypercorn on `127.0.0.1:8503`. Caddy terminates the local mkcert cert (TLS 1.3) and speaks **HTTP/1.1**, **HTTP/2**, and **HTTP/3** to the browser. Caddy then speaks HTTP/2 cleartext (`h2c`) to Hypercorn on loopback. FastAPI collection/review routes are sync `def` handlers. The default is one Hypercorn worker (`AUCTION_API_WORKERS=1`). Raise workers only after the UI queue is the limit; sessions are signed cookies, so extra workers do not need Redis. Do not add Redis or Lua for caching: warehouse SELECTs are already milliseconds, and the measured queue lives in the Python process. Postgres 16.16 runs in Colima as `auction-etl-db-1` on `127.0.0.1:5544` (`max_connections=100`, `shared_buffers=256MB`, `work_mem=16MB`, `random_page_cost=1.1`). Install Caddy with `brew install caddy`.

The 2026-12-18 breakpoint used isolated HTTPS `:8511`. Later v2 k6 used isolated HTTPS `:8512` in front of Hypercorn `:8513`. Both used throwaway `loadtest@example.invalid`. Live `:8501` was left alone. Isolated `:8511` stays down. Percentiles are nearest-rank with no interpolation; p100 is the max sample. Full tables, including p99.9 / p99.99 / p99.999 / p99.9999, every warehouse/account/identity table, randomized pgbench insert/update/delete/mix, and warehouse DML: [docs/warehouse-load-percentiles.md](docs/warehouse-load-percentiles.md).

| What | Measured 2026-12-18 |
| --- | --- |
| Idle collector loop (1 VU) | mixed p50 67 ms; shelf p50 146 ms; health p50 1.6 ms |
| Still interactive | through 8 concurrent VUs; shelf p50 268 ms |
| Tail break | 16 VUs: mixed p99 13.9 s |
| Interactive break | 24 VUs: mixed p50 1.01 s; shelf p50 1.88 s; first 20 s timeout |
| Process queue | 48 VUs: `/api/health` p50 321 ms |
| Saturation | 64 VUs: mixed p50 4.64 s; shelf p50 6.52 s; health p50 1.71 s |
| Ramp to 160 VUs | 3,838 requests, 0 HTTP errors, mixed p50 1.90 s, p99 14.6 s, p100 19.6 s; process stayed up |
| `owned_copy` shelf SQL | p50 2.60 ms (n=10,000) |
| pgbench random insert / update / delete / mix | 9,422 / 9,388 / 5,206 / 2,801 TPS, 0 failed |
| pgbench select-only (1,108,591 samples) | 13,862 TPS; p50 0.531 ms; p99.9999 31.698 ms; p100 31.712 ms |
| Read, 2 VUs, 45 s | mixed p50 57 ms; match p50 1.11 s; 0 fail |
| Sweep 1 → 8 VUs | 1 VU match p50 781 ms; 8 VU mixed p99 6.6 s |
| Soak, 2 VUs, 8 min | 7,212 requests, 0 fail; mixed p50 held 54–57 ms; shelf p50 150 ms |
| DB tune | ILIKE SQL p50 1.69 → 1.21 ms; collector page latency unchanged |

The warehouse SELECTs stay in milliseconds. One collector is fine. Past ~16–24 concurrent collector page loops the UI stops being interactive. Postgres tuning did not lift page latency.

Match queue used to be the slow page (~0.8 s of SQL) because `system.new_auction_assignment_queue` rebuilt every auction as JSON, then extracted title/catalog/url/`created_at` from that JSON and sorted the text. After revision `f4a8c2d1e907` and custom-plan execution, list SQL p50 is **27.7 ms** (**96.0%** below the old **693 ms**), search p50 is **32.7 ms** (**96.4%** below **906 ms**), and detail p50 is **0.61 ms** (**99.4%** below **101 ms**). Full nearest-rank tables from p50 through p99.9999 and p100, with percentage reduction: [docs/warehouse-load-percentiles.md](docs/warehouse-load-percentiles.md).

## How it is designed

One warehouse, four live ingest paths (+ optional Buyee), one review UI:

| Source | How it is acquired | Local money | Warehouse table |
| --- | --- | --- | --- |
| Yahoo Auctions | Public HTTPS closed search + item detail (`__NEXT_DATA__`), novelty stop | **JPY** | `warehouse.auction` `marketplace=yahoo_auction` |
| Yahoo フリマ | Public HTTPS closed search only (detail 429 under load), novelty stop; skips ids already on auction | **JPY** | `warehouse.auction` `marketplace=yahoo_fleamarket` |
| eBay | Headed completed/sold search from `profiles/chrome-cdp-facerecords`, exact raw-page import | **Listing display currency** (not automatically USD) | `warehouse.auction` `marketplace=ebay` |
| Gripsweat | Artist probe/import | **Official USD** on eBay duplicates (`sold_at`) | `warehouse.gripsweat_sale` |
| Buyee (optional / legacy) | Headed owner + closed watchlist; UI multisource defaults `--skip-buyee-detail` | **JPY** | `warehouse.auction` `marketplace=buyee` |

Identity is `(marketplace, listing_id)`. Yahoo Auctions / フリマ share numeric ids when the same lot appears on both; Review and ingest keep **auction**. eBay sold URLs are `https://www.ebay.com/itm/{id}`. Gripsweat archives the same sale as `https://gripsweat.com/item/{id}/...`.

Measured latency and warehouse counts: [docs/warehouse-load-percentiles.md](docs/warehouse-load-percentiles.md) (server breakpoint, every table, pgbench, k6) and ingest wall clocks in [docs/superpowers/specs/2026-11-19-performance-percentiles.md](docs/superpowers/specs/2026-11-19-performance-percentiles.md). Design/ADR: [docs/ADR-2026-11-19-yahoo-jp-replace-buyee-comps.md](docs/ADR-2026-11-19-yahoo-jp-replace-buyee-comps.md).

**Currency:** eBay completed/sold cards can be `US $`, `GBP`/`£`, `EUR`/`€`, `AU $`, `C $`, or a bare `$`. Bare `$` is a display amount on ebay.com, **not** official USD.

**Duplicates:** if the same `{id}` exists on eBay and Gripsweat, Collector Review keeps the native eBay row. **Gripsweat's sold amount on `sold_at` is the official transaction-day USD** for that duplicate, even if the eBay card shows `$` / GBP / EUR. The eBay local display amount stays on the eBay row.

**Offers:** when Gripsweat shows a struck asking price and a lower accepted price, the struck amount is the original price and the accepted amount is the sale, before shipping. US sales tax is 6.25% of the accepted price. The review labels those fields Original price and Accepted price for every best-offer sale.

**Buyee completeness:** every closed-watchlist identity must be in the warehouse with a listing ID, title, and JPY sold price. Live item-detail pages are extra enrichment, not the identity itself.

**My collection bills:** prefer **Import Buyee packages (headed)** or **Import eBay purchases (headed)** on My collection (Package Information PDFs / purchase history). File drop remains the fallback (Buyee invoice PDF, eBay order HTML, Record City paste). Album title and item price stay as they are; shipping/tax/fees come from the bill. **Leave out** / **Leave out all pending** remove unrelated queued rows without writing the shelf; dismiss skips packages/orders on later headed runs. Record City bulk invoices (`[Shipping]` + many line items) become one confirm row per line with shipping split across copies. **Fill same catalogs & titles** reuses a Discogs pressing (catalog + matrix from the API) onto other copies of that album without another search; leftovers get a best-effort catalog from the title or seller description, then one Discogs search only when the hit is unique. **My collection → Spend** is the expense view (week/month/year **line** charts, All platforms / one-platform filter, marketplace breakdown, expense table) so the Shelf tab stays inventory-only.

**Rate limits (summary):** Discogs authenticated pacing ~1.05s/call (60/min ceiling); Yahoo フリマ is search-only (detail 429 is sticky); Buyee headed fallback ~15–27s/listing; eBay stays headed Chrome. Full table: [docs/ENGINEERING.md §10](docs/ENGINEERING.md).

## Architecture overview

C4 diagrams (Level 1 context, Level 2 containers, Level 3 components). Full
history lives in [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) and
[`docs/ENGINEERING.md`](docs/ENGINEERING.md). Why these runtime choices were
made, plus the usual collector and operator workflows, are in
[`docs/ENGINEERING.md`](docs/ENGINEERING.md).

The live collector app is **partially Dockerized**. Colima Docker runs the
warehouse and the isolated Review copy. The live Yahoo door, Streamlit
sidecar, refresh workers, and headed Chrome stay Mac host processes.

| Piece | Runtime now | Docker? |
| --- | --- | --- |
| PostgreSQL `127.0.0.1:5544` (`auction-etl-db-1`) | Colima Docker, `compose.auction-etl.yml` | Yes |
| Isolated Review `https://localhost:8521` | `compose.collector-review.yml` Caddy + Hypercorn | Yes |
| Live Review `https://localhost:8501` | launchd `com.auction-etl.web-api`: host Caddy + Hypercorn | No, host |
| Streamlit sidecar `:8502` | Mac Python process | No, host |
| Refresh worker + `run_latest_auction_refresh.py` | Mac Python + headed Chrome profiles | No, host |
| Full-app / refresh images | `Dockerfile.auction-etl`, `Dockerfile.auction-etl.refresh` | Built for optional containers; live start does not use them |

### C4 Level 1 — System context

```mermaid
C4Context
    title Auction ETL — system context

    Person(collector, "Collector / operator", "Reviews comps; triggers refresh")

    System(etl, "Auction ETL", "Local collector workspace: Review UI, refresh, PostgreSQL warehouse")

    System_Ext(yahoo_oidc, "Yahoo OIDC", "Identifies the collector")
    System_Ext(ebay, "eBay", "Completed/sold")
    System_Ext(grip, "Gripsweat", "Archive / official USD")
    System_Ext(yahoo_auc, "Yahoo Auctions", "Public closed Japan auctions")
    System_Ext(yahoo_flea, "Yahoo フリマ", "Public closed Japan flea")
    System_Ext(buyee, "Buyee", "Watchlist + bills")
    System_Ext(discogs, "Discogs", "Pressing identity")
    System_Ext(fx, "FX rates", "Local currency to USD")

    Rel(collector, etl, "HTTPS localhost:8501")
    Rel(etl, yahoo_oidc, "OIDC callback localhost:8501")
    Rel(etl, ebay, "Headed Chrome")
    Rel(etl, grip, "Probe / audit + lookback")
    Rel(etl, yahoo_auc, "HTTPS novelty + lookback")
    Rel(etl, yahoo_flea, "HTTPS search-only + lookback")
    Rel(etl, buyee, "Headed owner")
    Rel(etl, discogs, "API")
    Rel(etl, fx, "Stamp USD")
```

### C4 Level 2 — Containers

```mermaid
flowchart TB
    Operator["Collector / operator"]

    subgraph Host["Mac host · live collector"]
        Caddy["Host Caddy 127.0.0.1:8501<br/>TLS 1.3 · HTTP/1.1 · HTTP/2 · HTTP/3"]
        API["Host Hypercorn 127.0.0.1:8503<br/>h2c · FastAPI + React"]
        Streamlit["Host Streamlit sidecar<br/>HTTP 127.0.0.1:8502"]
        Worker["Host refresh worker<br/>run_cloud_refresh_worker.py"]
        Refresh["run_latest_auction_refresh.py"]
        Chrome["Headed Chrome<br/>eBay + Buyee profiles"]
    end

    subgraph Docker["Colima Docker"]
        DB[("PostgreSQL auction-etl-db-1<br/>127.0.0.1:5544")]
        DockerCaddy["Review Caddy<br/>127.0.0.1:8521 HTTP/2"]
        DockerAPI["Review Hypercorn<br/>collector-api :8503"]
    end

    subgraph Sources["External systems"]
        YahooOIDC["Yahoo OIDC"]
        Markets["eBay · Gripsweat · Yahoo Auctions · Yahoo フリマ · Buyee · Discogs"]
    end

    Operator -->|"HTTPS HTTP/1.1 or HTTP/2 or HTTP/3"| Caddy
    Caddy -->|"h2c HTTP/2"| API
    API --> DB
    API --> YahooOIDC
    Operator -.->|"legacy dual-run"| Streamlit
    Operator -->|"HTTPS :8521 isolated"| DockerCaddy
    DockerCaddy -->|"h2c"| DockerAPI
    DockerAPI --> DB
    API -->|"enqueue refresh"| DB
    Worker --> Refresh
    Refresh --> Chrome
    Refresh --> Markets
    Refresh --> DB
```

### C4 Level 3 — Collector Review components

```mermaid
flowchart TB
    subgraph API["Host Hypercorn · FastAPI"]
        SPA["React SPA · web/dist"]
        Session["Signed-cookie SessionMiddleware"]
        Auth["auth · Yahoo OIDC"]
        Health["health"]
        ReviewR["review · match · artists"]
        CollectionR["collection"]
        AnalyticsR["analytics · library · pages"]
        RefreshR["refresh"]
    end

    subgraph Services["auction_etl services"]
        ReviewSvc["review_listings · tracked_listing_scope"]
        CollectionSvc["collection_shelf · billing · import · acquisition · spend"]
        IdentitySvc["discogs_identity · discogs_fill"]
        WarehouseSvc["warehouse · parse · fx"]
        JobsSvc["refresh_jobs · local_refresh_dispatch"]
    end

    DB[("PostgreSQL warehouse / account / ops")]
    Discogs["Discogs API"]

    SPA --> Session
    Session --> Auth
    Session --> Health
    Session --> ReviewR
    Session --> CollectionR
    Session --> AnalyticsR
    Session --> RefreshR
    ReviewR --> ReviewSvc
    CollectionR --> CollectionSvc
    CollectionR --> IdentitySvc
    AnalyticsR --> WarehouseSvc
    RefreshR --> JobsSvc
    ReviewSvc --> DB
    CollectionSvc --> DB
    IdentitySvc --> Discogs
    IdentitySvc --> DB
    WarehouseSvc --> DB
    JobsSvc --> DB
```

### C4 Level 3 — Refresh components

```mermaid
flowchart TB
    Worker["run_cloud_refresh_worker.py"]
    Latest["run_latest_auction_refresh.py"]
    LB["refresh_lookback<br/>cutoff = max(ended_at or sold_at) − N days"]
    YA["yahoo_auction novelty + lookback"]
    YF["yahoo_fleamarket search-only + lookback"]
    E["eBay headed sold+completed crawl"]
    G["Gripsweat probe / audit"]
    B["Buyee headed owner"]
    POST["features → classify → FX → doctor"]
    DB[("PostgreSQL")]

    Worker --> Latest
    Latest --> LB
    LB --> YA
    LB --> YF
    LB --> E
    LB --> G
    LB --> B
    YA --> POST
    YF --> POST
    E --> POST
    G --> POST
    B --> POST
    POST --> DB
    YA --> DB
    YF --> DB
    E --> DB
    G --> DB
    B --> DB
```

Daily refresh uses PostgreSQL `max(ended_at|sold_at) - lookback_days` (default 3)
so scrapes stop once pages fall below that floor.

### Backend breakdown

| Layer | What it owns |
| --- | --- |
| **Host Caddy + React/FastAPI** | Live UI on HTTPS `:8501`. Caddy terminates TLS and speaks HTTP/1.1, HTTP/2, and HTTP/3; Hypercorn serves the API on h2c `:8503`. Streamlit remains the `:8502` sidecar. No long marketplace crawls inside a request. |
| **Docker Review `:8521`** | Isolated Caddy + Hypercorn copy of the same UI. HTTP/2 only. Talks to the same warehouse. |
| **collection_*** / **purchase_ingest_*** | My collection: headed Buyee/eBay import, bills, leave-out/dismiss, shelf, charts. |
| **discogs_*** | Catalog search, release fetch, pressing upsert, same-catalog sibling fill (no HTTP when a pressing is already known). |
| **warehouse / parse / fx** | Canonical `(marketplace, listing_id)` sales, money, FX. |
| **scripts/run_latest_auction_refresh.py** | eBay + Gripsweat + Yahoo Auctions + Yahoo フリマ (+ optional Buyee) outside the UI process. |

Warehouse identity stays `(marketplace, listing_id)`. My collection overlays `warehouse.auction_collector` / `owned_copy` / `collection_bill*` for paid copies. Discogs pressings live in `pressing_identity` + `release_family`.

### Streamlit UI notes

Streamlit re-runs the page script on every widget change. That is why a save can look “glitchy”:

1. **Service reload** — My collection reloads backend modules only when their files change (not on every click). Reloading every run remounted AgGrid and blanked widgets.
2. **AgGrid remount** — After a shelf write, the grid key bumps once so rows match the warehouse. Scroll/selection reset is intentional for that write, not for ordinary clicks.
3. **Save banners** — “Next open copy” / “Saved …” lead with **catalog / matrix**, then artist and title — not `marketplace:listing_id`.

The key architectural boundary is deliberate:

- **Local PostgreSQL on 5544** is the authoritative warehouse.
- **Collector Review on HTTPS localhost:8501** is the review UI against that warehouse. Yahoo login needs that TLS certificate.
- **eBay** is a generalized local sold/completed crawl from tracked-artist
  searches, using hidden headed Google Chrome. It is not a FaceRecords
  seller handoff.
- **Buyee** uses the headed owner plus authenticated HTTPS watchlist crawl.
- **Gripsweat** uses probe/import against configured artist searches.
- **Git/GitHub** is the source and promotion boundary.
- **Vercel, Railway, and Neon** are out of the local data plane.

See [`docs/ENGINEERING.md`](docs/ENGINEERING.md) for stack, scrape, same-listing/OBO, and layout-change playbooks. See [`docs/RUNBOOK.md`](docs/RUNBOOK.md) for incidents already fixed. See [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) for historical Vercel + Neon topology that no longer defines data authority.

## Goals

- Preserve marketplace source provenance and deterministic auction identity.
- Incrementally ingest Yahoo Auctions, Yahoo フリマ, eBay, and Gripsweat auction data (Buyee optional).
- Maintain a canonical PostgreSQL warehouse.
- Normalize media, pressing, completeness, condition, price, and collector metadata.
- Support collector review, evidence intake, curation, analytics, and reporting.
- Coordinate refreshes with durable PostgreSQL job state.
- Keep long-running browser/marketplace execution outside HTTP request lifecycles.
- Preserve explicit staging and production promotion boundaries.

## How it works

1. Point every command at local `DATABASE_URL` on port **5544**.
2. Open Collector Review at `https://localhost:8501` with `AUCTION_ENV=development` and local TLS certs.
3. Ingest **eBay** through the local hidden-Chrome sold/completed crawl driven
   by tracked artists (`LH_Sold=1`, `LH_Complete=1`, `_sop=13`).
4. Ingest **Yahoo Auctions** + **Yahoo フリマ** (public HTTPS, novelty stop) and **Gripsweat** through probe/import via `scripts/run_latest_auction_refresh.py`. Buyee watchlist remains optional (`--skip-buyee` / `--skip-buyee-detail`).
5. Review and export from the warehouse. eBay+Gripsweat duplicates keep the eBay row and use the Gripsweat sold amount as the official transaction-day USD. Yahoo auction∩fleamarket same ids keep auction.

Commands are in **Start the application** and **Local marketplace ingest** below.

## Collector Review web UI

Default UI is the **React + Vite SPA** served by FastAPI under TLS at
`https://localhost:8501` (`web/`, `auction_etl/web_api/`). The legacy Streamlit
app (`app/collector_review.py`) remains available for parity checks and admin
write paths under dual-run.

### React surface (default)

| Area | What it covers |
| --- | --- |
| Review marketplace sales | Find-listings sidebar, media chips (All music / LP / CD / Cassette / 7″ / Lots / Magazines / Everything) with live counts, lot-format chips when Lots is selected, identity pile cards (Matched / Need a decision / Unmatched / Lots), AG Grid, bottom Discogs + completeness editor (region/condition autofill from Discogs) |
| Refresh marketplace sales | Marketplace status cards, What came in (window pills + activity), start/cancel jobs |
| Match new listings | Queue + warehouse pressing search, Discogs seed search, auction_intake preview/apply |
| Sales by pressing | Artist-first picker, then pressings; Analysis tabs for distribution charts |
| My collection / Completeness / Artists / … | Routed HCI nav with Streamlit-style emoji role cues; deeper admin write work still dual-run on Streamlit |

Gap tracker: [docs/superpowers/specs/2026-12-14-react-streamlit-gap.md](docs/superpowers/specs/2026-12-14-react-streamlit-gap.md). Dual-run backup notes: [docs/REACT_DUAL_RUN_BACKUP.md](docs/REACT_DUAL_RUN_BACKUP.md).

### Data shown

The main result set combines:

- native Yahoo Auctions and Yahoo フリマ warehouse auctions (JPY; same-id twins keep auction);
- native eBay warehouse auctions (local sold-card currency, with
  Gripsweat USD stamped on duplicates);
- Gripsweat-only sales after exact native-eBay listing-ID
  deduplication; and
- legacy Buyee watchlist rows when still present.

Result counts are calculated from the current database and are not
hard-coded in the application.

Recent-ingestion metadata keeps the real auction closing timestamp
separate from the date on which a listing first entered the warehouse.
The table exposes `Opened`, `Closed`, `Added`, `Activity`, and
`Date basis` independently.

### Start the application

One command brings up Postgres on port 5544 and the React UI (FastAPI + Vite SPA)
at `https://localhost:8501`. Before the first dual-run / proxy cutover, snapshot
the warehouse — see [docs/REACT_DUAL_RUN_BACKUP.md](docs/REACT_DUAL_RUN_BACKUP.md).
If Colima or the db container is missing, it creates them. If the volume is empty,
it restores the latest dump under `output/backups/` (never boots an empty warehouse).
Default `AUCTION_UI_MODE=react` (Streamlit retired from local start). Use
`AUCTION_UI_MODE=dual` for FastAPI on 8501 + Streamlit sidecar on 8502, or
`AUCTION_UI_MODE=streamlit` for the legacy TLS Streamlit app on 8501.

```bash
./scripts/backup-auction-warehouse.sh   # before proxy cutover
./scripts/start-local.sh
```

The log is `logs/collector-ui/start-local.log`. Stop the watcher with
`kill "$(cat logs/collector-ui/start-local.pid)"`.

Back up `auction_warehouse` to `output/backups/` (custom dump, sql.gz, metadata
TSVs including indexes). After a successful backup only the newest folder is
kept. Refresh completion and new shelf copies also trigger this backup.

```bash
./scripts/backup-auction-warehouse.sh
./scripts/enforce-local-warehouse-tuning.sh
```

The same app can be started by hand. Hypercorn stays on loopback `8503`; Caddy owns HTTPS `8501`:

```bash
cd ~/auction-etl
source .venv/bin/activate

export DATABASE_URL='postgresql+psycopg://auction:auction@127.0.0.1:5544/auction_warehouse'
export AUCTION_ENV=development
export OIDC_ENV=development
export OIDC_REDIRECT_URI='https://localhost:8501/oauth2callback'

mkdir -p .streamlit/certs
if [ ! -f .streamlit/certs/localhost.pem ]; then
  mkcert -install
  mkcert \
    -cert-file .streamlit/certs/localhost.pem \
    -key-file .streamlit/certs/localhost-key.pem \
    localhost 127.0.0.1 ::1
fi

.venv/bin/python scripts/run_web_api.py --host 127.0.0.1 --port 8503 --http &
./scripts/run_caddy.sh
```

For more than one collector page loop, keep Caddy in front. `AUCTION_API_WORKERS=2` is available, but a 20 Dec 2026 isolated k6 on this Mac did not beat one worker at 8 VUs (mixed p50 50.0 ms vs 47.9 ms). The default launch path stays at one worker until a measured queue says otherwise.

Open `https://localhost:8501` for Yahoo login. Yahoo requires HTTPS, including
localhost. Keep the Yahoo Developer redirect URI as
`https://localhost:8501/oauth2callback`. Collector Review serves that callback
with a local mkcert TLS certificate. HTTP 8501 cannot complete Yahoo login.

Yahoo OIDC login only identifies the operator. It does not import Yahoo Mail.
Japan auction inventory is ingested separately via public Yahoo Auctions /
フリマ HTTPS (not the OIDC session). Local Yahoo JP, eBay, Gripsweat, and
legacy Buyee rows live in PostgreSQL and stay invisible until they are
attached to that personal account. In development, Collector Review attaches
the local warehouse to the signed-in Yahoo account after login so Review is
not an empty first-run workspace.

Always use the project virtual environment. A system Python installation
may not include Streamlit or the repository dependencies.

### Local marketplace ingest

Yahoo Auctions, Yahoo フリマ, eBay, and Gripsweat all write to the same
warehouse (Buyee optional). eBay is a generalized local sold/completed crawl
from tracked artists, using the headed Google Chrome CDP owner on `profiles/chrome-cdp-facerecords`. Yahoo JP uses public
HTTPS + novelty stop (`auction_etl/services/yahoo_jp_ingest.py`). It is not a
FaceRecords seller handoff.

```bash
cd ~/auction-etl
source .venv/bin/activate
export DATABASE_URL='postgresql+psycopg://auction:auction@127.0.0.1:5544/auction_warehouse'
unset RAILWAY_ENVIRONMENT RAILWAY_ENVIRONMENT_ID RAILWAY_PROJECT_ID RAILWAY_SERVICE_ID RAILWAY_REPLICA_ID

# Add/enable artists in Collector Review, then start a local refresh.
# Streamlit queues the job and starts the local worker automatically.
# Direct CLI equivalent:
.venv/bin/python scripts/run_latest_auction_refresh.py \
  --database-url "${DATABASE_URL}" \
  --expected-database-name auction_warehouse \
  --expected-database-user auction \
  --skip-buyee-detail
```

UI multisource refresh defaults `--skip-buyee-detail` so Buyee WAF headed
detail does not dominate wall clock (~6.5 min in the measured full run).
Use `--skip-buyee` to omit Buyee entirely. Ingest percentiles:
[docs/superpowers/specs/2026-11-19-performance-percentiles.md](docs/superpowers/specs/2026-11-19-performance-percentiles.md).
Local API / warehouse load (nearest-rank, including p99.9 through p99.9999):
[docs/warehouse-load-percentiles.md](docs/warehouse-load-percentiles.md).

Teresa Teng eBay completed/sold item URLs (`itm/{id}`) are the sale
identity. Gripsweat often archives the same sale as `/item/{id}/`.
Those overlaps are expected. Native eBay still wins the visible row.
**Gripsweat's sold amount on `sold_at` is the official transaction-day USD**
for that duplicate, even when the eBay card is not USD. eBay sold cards
are local display currency; do not treat bare `$` as official USD. Sold
cards with no Gripsweat row are also expected.

```bash
.venv/bin/python scripts/compare_ebay_sold_to_gripsweat.py
```

That writes operator notes under gitignored `reports/` so the overlap
comb is kept next to the work without landing in git.

### Listing interaction

The Listings tab uses AG Grid rather than Streamlit's native
checkbox-selection dataframe.

- Hovering highlights the complete auction row.
- Clicking any normal cell opens that auction in the collector editor.
- Exactly one row is selected at a time.
- Marketplace, listing ID, and title remain pinned while scrolling.
- The `Listing` link opens the external auction page without selecting
  a different row.
- The sidebar search/jump control can locate a filtered listing by
  marketplace, listing ID, seller, or title.
- Selection is stored by the stable
  `(marketplace, listing_id)` identity rather than a row position.
- Changing filters or pages cannot silently redirect the editor to a
  different listing.

The Pressing groups tab also contains a grid. Browser tests must select
a visible AG Grid iframe because Streamlit creates component frames for
tab content that may currently be hidden.

### Search and reporting

The sidebar supports:

- marketplace filtering;
- free-text title, ID, seller, artist, matrix, and catalog search;
- recent additions;
- activity-date ranges;
- collector verdict;
- media type;
- collection status;
- auction or fixed-price sale type;
- local or normalized-USD price ranges; and
- configurable pagination.

The editor preserves automatic classification while allowing explicit
overrides for media type, catalog or matrix identity, pressing region,
pressing type, completeness, condition, verdict, collection ownership,
purchase information, and collector notes.

### What a row means

A sale is one record, a factory box, or a pile. The status mark says how far the review has gone. Lots have no Matched and All piles, so the mark is the way to see what is still open.

```mermaid
flowchart TD
    Sale["One sale"]
    Sale --> Kind{"What is in the sale?"}
    Kind -->|"One record, or a CD box such as CD BOX or 全5巻"| Search["Discogs search stays open"]
    Kind -->|"Photo, print, or a single magazine"| Paper["One condition. Discogs stays off"]
    Kind -->|"One format in the pile"| OneCount["One count, up to 20000"]
    Kind -->|"More than one format, such as LP 2 and EP 2"| Mixed["Choose each format, then a count for each"]
    Kind -->|"Magazines, or a pile counted in 冊"| Mag["Magazine bulk lot"]
    Search --> Mark["Status mark"]
    Paper --> Mark
    OneCount --> Mark
    Mixed --> Mark
    Mag --> Mark
    Mark --> Blank["Blank. A lot still missing media, count, condition, or verdict"]
    Mark --> Done["✓ Processed. Those four are filled"]
```

A bulk lot is processed when its media type, piece count, condition, and verdict are filled. A pile whose title states the count (枚, 点, 冊, 本, 個, コ, or an English count such as “lot of 6”), and already names the format, starts at VG+ and Reference only, so that past sale is processed without typing the same pair again. A title with no count stays for a manual piece count. Any one of those four still empty leaves the mark blank. On the Lots filter the pills are All lots, Not done, and Processed.

Each open sale shows its auction clock under the price: when it opened, when it closed, and how long it ran. Buyee times are Japan time. A sale that only has a date shows that date. A sale with no clock says so.

A mixed lot stores its counts as the first completeness-notes line, `Lot mix: LP 2, EP 2.` The disc count is the sum. A single-format lot keeps one number: records for an LP pile, CDs, EPs, cassettes, or magazines for the others.

On the Lots chip there are two charts. The top one is every pile. A switch under it opens one type: CD, cassette, LP, EP, mixed, a generalized bulk lot, or magazines. Across is the piece count. Up is the sold price in yen, so a dollar sale sits on the same axis. Hover shows the price in the sale's own currency, and in USD when that amount is already stored. Click a point to open that sale under the listings table, where notes and the rest of the record are edited. A pile with no count is left off.

### Pressing, completeness, and catalog search

A listing is one format. LP, EP / 7", and 12" stay vinyl. A CD has a booklet and no poster. A cassette has a lyric card and no obi or poster. A photo, print, or magazine is not a record. A CD box, including a title that says CD BOX or 全5巻, is one release and keeps the Discogs search. A lot is several copies and skips pressing identification. An LP lot counts records, a CD lot counts CDs, an EP lot counts EPs, a cassette lot counts cassettes, and a magazine lot is a Magazine bulk lot. A pile counted in 冊, or a DVDマガジン, is a magazine lot. A mixed lot is more than one of those formats: choose which formats are in the pile, then enter how many of each. The title LP 2 枚とEP 2 枚 opens as a mixed lot with 2 LPs and 2 EPs.

Obi is a Japanese pressing only. Hong Kong, Taiwan, Singapore, and any other set region save Obi as No.

An LP is complete when this copy still has the paper the factory included. The insert control names that pack, and it names a missing insert separately:

- **Yes.** The insert is here, with the obi and pin-up this pressing used.
- **Missing the insert.** The pressing included an insert. This copy does not have it, so the copy is not complete. The obi and pin-up can still be here.
- **Insert only.** That sheet is here, and it is all the factory included. Obi and pin-up lock to No.
- **Pin-up is the insert.** The pin-up is the sheet. There is no separate poster.
- **Factory no insert.** This pressing never included an insert. Pin-up is No. A Japanese pressing can still have an obi.

A sealed copy locks the record and jacket, or the disc and case, to S. LP and EP grades are Goldmine. CD and cassette grades are the shop letters S–D and Goldmine.

Disc count comes from the Discogs release. A single LP is 1. A double LP is 2. Use this keeps the grades and completeness already on the form. Save opens the next listing in the current pile.

Catalog search takes a catalog number or an album name. A catalog number is searched across Discogs, including a soundtrack filed under another artist. An album name stays on the listing artist. The listing's format is listed first. A catalog printed in the seller's description is the pressing. On a Gripsweat page that number is in the item text under the sold price, as in Cal 04-1056, and the price and feedback count are not read as a catalog. Cover comparison uses the sleeve photo's pixels and colors. The same catalog can still be a different cover.

### Safety

Loading, filtering, pagination, hovering, row selection, report
generation, and browser acceptance are read-only.

A database write occurs only after pressing
`Save collector record`. That operation updates the selected
`warehouse.auction_collector` identity and does not prune warehouse
auctions.

`Refresh database` clears Streamlit's cached query result. It does not
crawl marketplaces, synchronize staging data, prune rows, or operate
Docker or Colima.

### Focused tests

```bash
source .venv/bin/activate

python -m pytest -q             tests/test_collector_hover_click_grid.py             tests/test_collector_hover_click_acceptance_source.py             tests/test_live_collector_pagination.py             tests/test_main_review_recent_integration.py             tests/test_duplicate_dataframe_columns.py
```

### Real browser acceptance

Start Collector Review first, then run:

```bash
source .venv/bin/activate

evidence_dir="logs/manual-hover-click-$(date +%Y%m%d-%H%M%S)"

python scripts/accept_collector_hover_click.py             --evidence-dir "${evidence_dir}"             --keep-open-seconds 5
```

The acceptance test:

1. ignores AG Grid frames inside hidden tabs;
2. locates a visible listing row;
3. confirms that checkbox selection is absent;
4. confirms full-row hover and the pointer cursor;
5. clicks a non-link cell;
6. verifies that the collector editor opens; and
7. saves screenshot and JSON evidence without changing the database.

Add `--headless` for non-interactive execution.
<!-- collector-review-ui:end -->

<!-- collector-save-upsert:start -->
### Collector metadata saves

Before updating collector metadata, Collector Review ensures that the
selected `(marketplace, listing_id)` has a row in
`warehouse.auction_collector`.

The ensure-row statement uses a PostgreSQL
`INSERT ... VALUES ... ON CONFLICT DO NOTHING` operation. Both identity
parameters are explicitly cast to `character varying`, matching the
warehouse identity columns and preventing ambiguous Psycopg parameter
inference.

Clicking `Save collector record` is the only action in the review
workflow that writes collector metadata. Searching, filtering,
hovering, selecting rows, changing pages, opening external listing
links, and browser acceptance remain read-only.
<!-- collector-save-upsert:end -->

<!-- collector-filtered-export:start -->
## Filtered and recent-ingestion exports

Auction ETL automates a real collector workflow: continuously collecting
completed eBay and Buyee auction results, preserving source provenance,
normalizing marketplace-specific fields, classifying physical media and
pressings, reviewing uncertain records, and producing collector reports.

The Listings tab includes an
**Export filtered or recent ingestion listings** panel with three
independent actions:

1. **Prepare filtered export** exports every historical and recent row
   matching the current sidebar filters.
2. **Prepare recent-in-filter export** exports recent ingestion rows that
   also match the selected marketplace, search, seller, date interval,
   media, verdict, sale type, collection, and price filters.
3. **Prepare all recent ingestion** exports the established recent
   ingestion set regardless of sidebar filters.

The recent set uses the integrated `_is_recent_addition` metadata when
available. Batch and ingestion-date fields provide fallbacks for sources
that do not expose that flag.

CSV, Excel, JSON, and plain-text exports preserve every dataframe column,
including automatic classifications, collector overrides, audit fields,
recent-ingestion metadata, activity timestamps, source information, and
custom recovery columns.

Markdown and Word exports are intentionally collector-optimized and group
listings by media type while presenting title, pressing, catalog or
matrix identity, condition, seller, bids, tax, totals, dates, notes, and
auction URL.

The media selector can export all matches in one file, one selected media
type, or a ZIP containing one file per media type.

Deduplication prefers native eBay warehouse records over matching
Gripsweat archive records sharing the same listing ID. On those
duplicates, the Gripsweat USD amount on the sale date is the official
transaction-day USD. Exporting is read-only and never deletes or
modifies warehouse records.
<!-- collector-filtered-export:end -->

<!-- BEGIN AUCTION_ETL_CLOUD_ARCHITECTURE -->

## Architecture and deployment status

The authoritative architecture is documented in [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

The accepted runtime is local: Collector Review on HTTPS `localhost:8501`, PostgreSQL at `127.0.0.1:5544/auction_warehouse`, and four live marketplace ingest paths (Yahoo Auctions, Yahoo フリマ, eBay, Gripsweat; Buyee optional) that all write that warehouse. Vercel, Railway, and Neon are deferred shells, not the data plane.

```mermaid
flowchart LR
    Start["./scripts/start-local.sh"]
    Watch["Watcher. Restarts the app or the database if either stops"]
    Caddy["Caddy HTTPS :8501<br/>TLS 1.3 HTTP/1.1 HTTP/2 HTTP/3"]
    API["Hypercorn :8503<br/>h2c FastAPI + React"]
    Streamlit["Streamlit sidecar :8502"]
    DB[("Local PostgreSQL 5544 auction_warehouse")]
    Backup["./scripts/backup-auction-warehouse.sh"]
    Out["output/backups. Gitignored"]
    EbayOp["Headed eBay operator"]
    YahooJP["Yahoo JP HTTPS novelty"]
    Grip["Gripsweat probe / import"]
    Buyee["Headed Buyee owner optional"]
    Sources["Completed/sold marketplaces"]

    Start --> Watch
    Watch --> Caddy
    Watch --> API
    Watch --> Streamlit
    Watch --> DB
    Caddy -->|"h2c"| API
    API --> DB
    DB --> Backup
    Backup --> Out
    EbayOp --> Sources
    YahooJP --> Sources
    Grip --> Sources
    Buyee --> Sources
    EbayOp --> DB
    YahooJP --> DB
    Grip --> DB
    Buyee --> DB
```

Current architecture status:
  * Local warehouse counts (2026-11-19 measured): Yahoo Auctions 401, Yahoo フリマ 391, eBay 1,601, Buyee 1,014, Gripsweat sale 897.
  * eBay ingest is a generalized local sold/completed crawl from tracked
    artists (`LH_Sold=1`, `LH_Complete=1`, `_sop=13`) using hidden Chrome.
  * Yahoo JP uses public HTTPS + novelty (`yahoo_jp_ingest`); flea is search-only.
  * Buyee remains optional/legacy; Gripsweat uses configured artist probe/import.
  * Phase-D account tenancy remains in the product, with Collector Review login on HTTPS localhost:8501.
  * Vercel/Railway/Neon must not be pointed at this loopback database.

- Durable refresh coordination lives in local PostgreSQL.
- Railway is deferred (trial expired) and is not part of the accepted local runtime.
- Compatibility identifiers such as `auction_etl`, `~/auction-etl`, and `auction-etl-staging` remain unchanged for now.

<!-- COLLECTOR_LEDGER_PHASE_D_AUTH_ACCOUNTS -->
## Phase D — authentication and private accounts

The earlier hosted deployment, then called Collector Ledger, added OIDC authentication, personal accounts,
account-scoped marketplace visibility, private collector curation,
account-owned tracked artists/refresh jobs, and isolated Buyee connection
state.

See `docs/PHASE_D_AUTH_ACCOUNT_ARCHITECTURE.md` and the generated
`docs/ACCOUNT_SCOPING_MATRIX.generated.md`.

## Phase D auth/account tenancy closeout

Phase D is merged into `main` and accepted for the current staging architecture.

- Visible listings: **1440**
- Tracked artists: **3**
- Marketplace searches: **5**
- Owner account acceptance: **PASS**
- Historical 58-identity staging restore: **complete**
- Owner backfill: **complete**
- Stale `1441` acceptance invariant: **removed**
- Phase-D post-merge smoke: **PASS**

This milestone records the completed staging/account-tenancy state. It does not represent production runtime/data cutover; refresh-worker hosting and production promotion remain separate explicit operations.
