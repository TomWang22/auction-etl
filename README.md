# Auction ETL

Auction ETL is the local workspace for **one collector**. Collector Ledger was the earlier hosted name. The repository and Python package stay `auction-etl` / `auction_etl`.

Local PostgreSQL at `127.0.0.1:5544/auction_warehouse` is the data authority. Vercel and Railway must not point at that database. Neon stays until a separate deletion gate. See [docs/LOCAL_AUTHORITY_CUTOVER.md](docs/LOCAL_AUTHORITY_CUTOVER.md).

## What problem we aim to solve

One collector needs completed record, CD, cassette, and paper sales from several marketplaces in one warehouse, then a review desk that can match pressings, keep owned copies, and refresh without losing provenance.

| Source | Job in this warehouse |
| --- | --- |
| Yahoo Auctions | Public closed Japan auctions. JPY. `marketplace=yahoo_auction`. |
| Yahoo フリマ | Public closed Japan flea sales. JPY. Search-only ingest. |
| eBay | Completed and sold listings for tracked artists. Card currency is that listing's display currency. |
| Gripsweat | Archive of the same kind of sale. Same eBay item id: Gripsweat USD is the official sold price. |
| Buyee | Legacy Japan watchlist and bills. Japan comps prefer Yahoo Auctions + フリマ. Same Yahoo id on both surfaces: auction wins. |

Identity is `(marketplace, listing_id)`. Sign-in only identifies the collector. The warehouse stays on this machine.

## Why this v2 overhaul, before v3

v2 is the last runtime overhaul before v3. The live door had to terminate Yahoo HTTPS, multiplex the Review UI, and stay on this Mac. Caddy now speaks HTTP/1.1, HTTP/2, and HTTP/3 on `127.0.0.1:8501`. Hypercorn serves h2c on `:8503`. Match-queue SQL no longer rebuilds every auction as JSON. The warehouse stayed local. Redis, Kubernetes, and NodePort stayed out because one collector on loopback does not need them.

The short map below is the problem, the architecture, and the breakdown. Why each stack choice was made, and the measured breakthroughs, are in [`docs/ENGINEERING.md`](docs/ENGINEERING.md). v3 can take the remaining Python page latency, completeness SQL, and Docker HTTP/3 UDP. The v2 door itself is closed.

## Architecture overview

C4 Level 1 is the system and its outside services. Level 2 is the running processes. Level 3 opens Collector Review and refresh.

Why this stack, why the v2 overhaul, the usual collector loop, and the measured breakthroughs: [`docs/ENGINEERING.md`](docs/ENGINEERING.md). Full historical topology: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

The live collector app is **partially Dockerized**. Colima Docker runs the warehouse and isolated Review `:8521`. Live Review, Streamlit, refresh, and headed Chrome stay Mac host processes.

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
        Worker["Host refresh worker"]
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

Daily refresh uses PostgreSQL `max(ended_at|sold_at) - lookback_days` (default 3).

## Breakdown

| Piece | Runtime now | Docker? |
| --- | --- | --- |
| PostgreSQL `127.0.0.1:5544` (`auction-etl-db-1`) | Colima Docker, `compose.auction-etl.yml` | Yes |
| Isolated Review `https://localhost:8521` | `compose.collector-review.yml` Caddy + Hypercorn | Yes |
| Live Review `https://localhost:8501` | launchd `com.auction-etl.web-api`: host Caddy + Hypercorn | Host |
| Streamlit sidecar `:8502` | Mac Python process | Host |
| Refresh worker + `run_latest_auction_refresh.py` | Mac Python + headed Chrome profiles | Host |
| Full-app / refresh images | `Dockerfile.auction-etl`, `Dockerfile.auction-etl.refresh` | Optional; live start does not use them |

| Layer | Owns |
| --- | --- |
| Host Caddy `:8501` | mkcert TLS 1.3. HTTP/1.1, HTTP/2, and HTTP/3 to the browser. Bind `127.0.0.1`. |
| Host Hypercorn `:8503` | FastAPI + React over h2c. Default `AUCTION_API_WORKERS=1`. |
| Docker Review `:8521` | Isolated Caddy + Hypercorn copy. HTTP/2 only. Same warehouse. |
| Refresh | Marketplace crawls outside the HTTP request. Enqueues `ops.refresh_job`. |
| Warehouse | `(marketplace, listing_id)` sales, owned copies, bills, pressings, jobs. |

```mermaid
flowchart LR
    Browser["Browser"]
    Caddy["Caddy :8501<br/>TLS 1.3 HTTP/1.1 HTTP/2 HTTP/3"]
    API["Hypercorn :8503<br/>h2c FastAPI + React"]
    DB[("PostgreSQL :5544")]
    Refresh["Refresh worker"]
    Markets["Marketplaces"]

    Browser --> Caddy
    Caddy -->|"h2c"| API
    API --> DB
    Refresh --> Markets
    Refresh --> DB
```

Collector doors: Home, My records, Market prices, Keep data fresh, Review, Match. Streamlit on `:8502` is the dual-run sidecar.

Warehouse SELECTs stay in milliseconds. One collector is fine. Measured limits, nearest-rank percentiles, and the pcap proofs live in [`docs/warehouse-load-percentiles.md`](docs/warehouse-load-percentiles.md) and [`docs/ENGINEERING.md`](docs/ENGINEERING.md). The latest product-wide HTTP/1.1, HTTP/2, and HTTP/3 transport bench is [`docs/transport-benchmark.md`](docs/transport-benchmark.md). Isolated `:8511` stays down. Later k6 used isolated `:8512`. Load tests use throwaway `loadtest@example.invalid`. Live `:8501` is the operator door. Do not add Redis or Lua for caching: the measured queue lives in the Python process.

eBay + Gripsweat duplicates keep the eBay row. Gripsweat sold USD on `sold_at` is the official transaction-day amount. Bare `$` on ebay.com is display currency, not official USD.

## New user: working operations

1. Install tools. Keep Colima as Docker, Kubernetes off:

```bash
brew install caddy mkcert colima uv
colima start --cpu 4 --memory 4 --disk 60
```

2. Install the app:

```bash
cd ~/auction-etl
uv sync
uv run playwright install chrome
```

3. Copy secrets. Fill Yahoo OIDC and Discogs in the gitignored files. Never commit `.streamlit/secrets.toml` or `.env.auction-etl.private`.

```bash
cp .env.auction-etl.example .env.auction-etl.private
cp .streamlit/secrets.toml.example .streamlit/secrets.toml
```

Yahoo redirect URI stays `https://localhost:8501/oauth2callback`. Google Chrome is required for eBay and Buyee.

4. Create local TLS certs:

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

Keep `https://localhost:8501` after Cursor quits with `./scripts/install_web_api_launchagent.sh`. Confirm the live door:

```bash
curl -sk --http2 -D - -o /dev/null https://127.0.0.1:8501/api/health
```

The response must be `HTTP/2 200`, `via: 2.0 Caddy`, and `server: hypercorn-h2`. `curl -sk --http1.1` must return `HTTP/1.1 200`. Homebrew `curl -sk --http3-only` must return `HTTP/3 200`. Do not start Streamlit TLS on port 8501.

6. Sign in at `https://localhost:8501` with Yahoo.

7. Sign in to eBay in the headed owner before the first sold-search refresh. Use the **password**, not a passkey:

```bash
AUCTION_CHROME_VISIBLE=1 .venv/bin/python scripts/ensure_ebay_owner.py \
  --storage-state ~/.auction-etl/private/ebay-storage-state.json \
  --background
```

That opens Google Chrome on `profiles/chrome-cdp-facerecords`. Recovery: [docs/RUNBOOK.md](docs/RUNBOOK.md).

8. If you use Buyee, sign in once on `profiles/buyee`:

```bash
AUCTION_CHROME_VISIBLE=1 .venv/bin/python scripts/ensure_buyee_owner.py
```

9. Add artists in Collector Review, then start a refresh.

Hand start, if needed. Hypercorn stays on `8503`; Caddy owns HTTPS `8501`:

```bash
export DATABASE_URL='postgresql+psycopg://auction:auction@127.0.0.1:5544/auction_warehouse'
export AUCTION_ENV=development
.venv/bin/python scripts/run_web_api.py --host 127.0.0.1 --port 8503 --http &
./scripts/run_caddy.sh
```

Direct CLI refresh:

```bash
.venv/bin/python scripts/run_latest_auction_refresh.py \
  --database-url "${DATABASE_URL}" \
  --expected-database-name auction_warehouse \
  --expected-database-user auction \
  --skip-buyee-detail
```

This milestone does not represent production runtime/data cutover. Refresh-worker hosting and production promotion remain separate explicit operations.

## Phase D — authentication and private accounts

OIDC authentication, personal accounts, and account-scoped visibility: [`docs/PHASE_D_AUTH_ACCOUNT_ARCHITECTURE.md`](docs/PHASE_D_AUTH_ACCOUNT_ARCHITECTURE.md).

Phase D is merged into `main`. Owner account acceptance: **PASS**. This records the completed account-tenancy state. It does not represent production runtime/data cutover.
