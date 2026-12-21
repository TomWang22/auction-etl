# Auction ETL — engineering guide

Single local product: one collector’s Yahoo Auctions / Yahoo フリマ / eBay /
Gripsweat sales (Buyee optional legacy) in one PostgreSQL warehouse, reviewed
in Collector Review (Caddy + React/FastAPI). Streamlit remains the dual-run
sidecar. Purchases land from eBay / Buyee / Record City on My collection;
My collection → Spend is the expense view.

This document answers **why the stack was picked this way**, **why the v2
overhaul happened before v3**, records the **breakthroughs**, and keeps the
usual collector workflow, operator workflow, scrape, intake, duplicates,
rate limits, and site-layout recovery map.

The short product map is [`../README.md`](../README.md): the problem, the
architecture, and the breakdown. Companion ops history: [`RUNBOOK.md`](RUNBOOK.md).
C4 diagrams and dockerized status: [`ARCHITECTURE.md`](ARCHITECTURE.md).
Measured HTTP and warehouse percentiles:
[`warehouse-load-percentiles.md`](warehouse-load-percentiles.md).
Latest product-wide transport bench:
[`transport-benchmark.md`](transport-benchmark.md).

---

## Why we chose this shape

Auction ETL is a one-collector local workspace. The warehouse, the review
UI, and the marketplace crawls all live on this Mac. Cloud hosts stay out of
the data plane because headed Chrome, Yahoo’s `localhost:8501` callback, and
the local dump/restore loop do not fit a request-scoped worker.

| Choice | Why this, and not the other path |
| --- | --- |
| One local PostgreSQL warehouse | Sales, owned copies, refresh jobs, and account visibility need one identity: `(marketplace, listing_id)`. A second cloud database would split authority. |
| Colima Docker for Postgres | The warehouse is reproducible, backed by a named volume, and published only on `127.0.0.1:5544`. Recreating the container keeps the same dump/restore contract. |
| Partial Docker, live door on the host | Postgres and isolated Review `:8521` run in Docker. Live Review, Streamlit, refresh, and headed Chrome stay host processes so launchd, mkcert, and Chrome profiles keep working. |
| Host Caddy on `:8501` | Yahoo OIDC requires HTTPS. Caddy terminates the mkcert cert, speaks HTTP/1.1, HTTP/2, and HTTP/3 to the browser, and keeps the public door separate from the API process. |
| Hypercorn on `:8503` over h2c | uvicorn could not speak HTTP/2. Caddy proxies HTTP/2 cleartext to Hypercorn so the live hop multiplexes without a second TLS cert on the API. |
| HTTP/3 on live `:8501` only | Host Caddy can bind UDP 8501 on loopback. Docker Review stays HTTP/2 because Colima’s SSH port forwarder does not carry container UDP to the Mac. |
| Bind Caddy to `127.0.0.1` | The warehouse and Chrome profiles are local. Publishing the door on the LAN would expose a one-collector app without a LAN auth story. |
| Signed-cookie sessions, no Redis, no Lua | One collector, one Hypercorn worker. Warehouse SELECTs are milliseconds. Extra cache servers would add failure modes without shortening the measured UI queue. |
| One Hypercorn worker by default | Isolated k6 on 20 Dec 2026 did not beat one worker at 8 VUs. Raise `AUCTION_API_WORKERS` only after the Python queue is the limit. |
| React/FastAPI as the live UI | Collector doors (My records, Market prices, Keep data fresh) are a SPA. Streamlit stays on `:8502` while dual-run pages remain useful. |
| Refresh outside the HTTP request | Marketplace crawls last minutes and own Chrome. A Review click enqueues `ops.refresh_job`; the host worker runs `run_latest_auction_refresh.py`. |
| Headed Google Chrome for eBay and Buyee | Those sites challenge or block true headless Chromium. The persistent profiles keep the signed-in owner. |
| Yahoo Auctions + フリマ for Japan comps | Public closed search covers the market. Buyee watchlist is watched-only and operationally heavy. Buyee stays for bills and history. See [`ADR-2026-11-19-yahoo-jp-replace-buyee-comps.md`](ADR-2026-11-19-yahoo-jp-replace-buyee-comps.md). |
| Yahoo フリマ search-only | Detail bursts 429 the whole flea host for many minutes. Refresh must keep going after a flea pause. |
| Three-day lookback | Daily refresh stops at `max(ended_at\|sold_at) - 3 days` so a routine run does not walk archives back to 2014. |
| Gripsweat as official USD on eBay twins | eBay cards show display currency. When Gripsweat has the same listing id, its sold USD is the transaction-day amount. Review still shows the native eBay row. |
| Yahoo OIDC, no local password DB | Sign-in only identifies the collector. Authorization resolves the Yahoo subject to an account; the browser never supplies `account_id` as truth. |
| mkcert names `localhost`, `127.0.0.1`, `::1` | The Yahoo callback is `https://localhost:8501/oauth2callback`. Extra hostnames need a cert and Yahoo-app change first. |
| No Kubernetes, NodePort, or MetalLB | There is one Mac and a loopback door. HTTP/1.1, HTTP/2, and HTTP/3 all terminate on host Caddy `127.0.0.1:8501`. NodePort, MetalLB, and socat are the expensive cluster path used by other labs. Custom SNI is Caddy cert selection. |
| No gRPC in this app | The collector UI is a browser talking HTTPS. Marketplace and Discogs traffic is HTTPS or a local Chrome CDP owner. |
| Isolated Docker Review `:8521` | A container copy can prove the Caddy/Hypercorn split without taking the live Yahoo door. |
| Isolated load ports `:8511`–`:8515` stay down | Load tests use a throwaway account and isolated ports. Live `:8501` is the operator door. |
| Nearest-rank percentiles, p100 = max | Interpolation would invent a sample the run never saw. |
| Vercel / Railway / Neon stay detached | They are historical shells. They must not connect to the loopback warehouse. See [`LOCAL_AUTHORITY_CUTOVER.md`](LOCAL_AUTHORITY_CUTOVER.md). |

The live collector app is **partially Dockerized**. Colima runs
`auction-etl-db-1` and `auction-etl-review-*`. Host launchd runs
`com.auction-etl.web-api` (`scripts/run_collector_front.sh`): Hypercorn, then
Caddy.

## Why this stack

| Question | Answer |
| --- | --- |
| Why one local warehouse? | Sales, owned copies, and jobs share identity `(marketplace, listing_id)`. A second cloud database would split authority. |
| Why Colima Docker for Postgres? | Named volume, loopback `5544`, dump/restore stays the recoverability contract. |
| Why is the live door a host process? | Yahoo callback, mkcert, launchd, and headed Chrome profiles already live on this Mac. |
| Why Caddy? | Yahoo OIDC needs HTTPS. Caddy terminates TLS and speaks HTTP/1.1, HTTP/2, and HTTP/3 on loopback. |
| Why Hypercorn, not uvicorn? | uvicorn could not speak HTTP/2. Caddy proxies h2c to Hypercorn on `:8503`. |
| Why HTTP/3 on host Caddy only? | Host Caddy can bind UDP 8501. Colima SSH port forwarding does not carry Docker UDP, so `:8521` stays HTTP/2. |
| Why bind `127.0.0.1`? | One-collector warehouse. The door stays on this Mac. |
| Why no Redis or Lua? | One collector, one worker. Warehouse SELECTs are milliseconds. Extra cache servers add failure modes. |
| Why one Hypercorn worker? | Isolated k6 on 20 Dec 2026 did not beat one worker at 8 VUs. |
| Why React/FastAPI? | Collector doors are a SPA. Streamlit stays on `:8502` for dual-run. |
| Why refresh outside HTTP? | Marketplace crawls last minutes and own Chrome. |
| Why headed Google Chrome? | eBay and Buyee challenge true headless Chromium. |
| Why Yahoo for Japan comps? | Public closed search covers the market. Buyee stays for bills and history. |
| Why フリマ search-only? | Detail bursts 429 the flea host. Refresh must keep going. |
| Why three-day lookback? | Daily refresh stops at `max(ended_at\|sold_at) - 3 days`. |
| Why Gripsweat USD on eBay twins? | eBay cards show display currency. Matching Gripsweat id is the transaction-day USD. |
| Why Yahoo OIDC? | Sign-in identifies the collector. The browser never supplies `account_id` as truth. |
| Why these cert names? | Callback is `https://localhost:8501/oauth2callback`. Cert SANs: `localhost`, `127.0.0.1`, `::1`. |
| Why no Kubernetes, NodePort, or MetalLB? | One Mac, one loopback door. Those labs publish HTTP/3 through a cluster Service. This app does not. |
| Why no gRPC? | The collector UI is a browser talking HTTPS. |
| Why isolated `:8521`? | Prove the Caddy/Hypercorn split without taking the Yahoo door. |
| Why nearest-rank percentiles? | Interpolation would invent a sample the run never saw. p100 is the max. |
| Why keep Vercel / Railway / Neon detached? | Historical shells. They must not connect to loopback Postgres. |

---

## Why this v2 overhaul, before v3

v2 closed the Collector Review runtime. v3 starts after this closeout.

The v1 live door was Streamlit TLS or uvicorn HTTP/1.1 on the public port.
The browser hop did not multiplex. Match queue SQL rebuilt every auction as
JSON, then extracted title, catalog, url, and `created_at` from that JSON.
The warehouse was already local. The Review path was not yet a proven TLS
HTTP/2 door, and HTTP/3 had not been shown on the wire.

v2 existed to make one collector’s Review desk fast enough, multiplexed, and
proven, without turning a one-Mac warehouse into a cluster.

| v2 change | Why we did it |
| --- | --- |
| Caddy in front of the API | Yahoo OIDC needs HTTPS on `localhost:8501`. TLS belongs on the public door. The API process stays private on loopback. |
| Hypercorn h2c on `:8503` | uvicorn could not speak HTTP/2. Caddy proxies HTTP/2 cleartext so the live hop multiplexes without a second TLS cert on the API. |
| Raise Hypercorn keep-alive | Default `keep_alive_max_requests=1000` sent GOAWAY and Caddy turned in-flight streams into 502. Live keep-alive is now `1_000_000`. |
| Match queue SQL rewrite | The JSON rebuild made Match the slow page. Revision `f4a8c2d1e907` cut list SQL p50 from **693 ms** to **27.7 ms**. |
| Measure before adding workers or Redis | Isolated k6 did not beat one worker at 8 VUs. Warehouse SELECTs were already milliseconds. Extra cache servers would not shorten the Python queue. |
| HTTP/3 on host Caddy | Host Caddy can bind UDP 8501. A curl HTTP/3 200 is not enough. The pcap had to show QUIC v1, Initial, Handshake, 1-RTT, ALPN `h3`, and a decrypted GET. |
| 0-RTT | Optional for the QUIC gate. A quic-go client with a session cache proved Caddy accepted QUIC packet type 1. |
| HTTP/1.1, HTTP/2, and HTTP/3 | Those are the three browser protocols. The 87-GET walk proved all three on the same loopback door. |
| Loopback, no NodePort | One Mac. Host Caddy on `127.0.0.1` is the cheap path. A cluster Service is for a later LAN or second machine. |
| Partial Docker | Postgres and isolated Review `:8521` belong in Colima. Live Review, Streamlit, refresh, and headed Chrome stay host processes so launchd, mkcert, and Chrome profiles keep working. |
| Short README, long engineering guide | A new reader needs the problem, the architecture, and the breakdown. The why and the breakthroughs belong here. |

### What v2 closed

- Live Collector Review on host Caddy `:8501` with TLS 1.3 and HTTP/1.1, HTTP/2, and HTTP/3.
- Hypercorn h2c on `:8503`, one worker by default, signed-cookie sessions.
- Match queue SQL rewrite and nearest-rank load tables.
- Wire proof: pcap for HTTP/2, HTTP/3, 0-RTT, and the three-protocol walk.
- Isolated Docker Review `:8521` as the spare HTTP/2 door.
- C4 Level 1–3, dockerized status, and this why-guide.

### What v3 can take

- Shelf and Review page latency still sit in Python enrichment on one sync worker. The shelf SELECT is about **2.6 ms**.
- Completeness alerts remain the next SQL cost on Match, about **64 ms** p50.
- Docker Review `:8521` stays HTTP/2 because Colima SSH port forwarding does not carry UDP.
- A LAN door, Kubernetes, NodePort, or MetalLB wait until a second machine or a real LAN IP is required.
- gRPC stays out. The collector UI is a browser talking HTTPS.

v2 did not load-test the operator account. Throwaway `loadtest@example.invalid` was the load identity. Operator owned copies stayed 68.

---

## Breakthroughs

These are the measured wins. Full tables: [`warehouse-load-percentiles.md`](warehouse-load-percentiles.md). Product-wide sequential transport percentiles: [`transport-benchmark.md`](transport-benchmark.md).

| Breakthrough | What changed | Evidence |
| --- | --- | --- |
| Match queue SQL | View rebuilt every auction as JSON, then extracted fields from text. Revision `f4a8c2d1e907` plus custom-plan execution. | List SQL p50 **27.7 ms**, **96.0%** below **693 ms**. Search p50 **32.7 ms**. Detail p50 **0.61 ms**. |
| HTTP/2 live door | Caddy TLS HTTP/2 on `:8501`, Hypercorn h2c on `:8503`. | Live pcap ALPN `h2`. Keep-alive 1,200 health GETs, one backend TCP, stream ids 1..2399. |
| HTTP/3 live door | Host Caddy UDP 8501. `--http3-only`, SNI `localhost`. | QUIC v1, Initial + Handshake + 1-RTT, ALPN `h3`, decrypted HTTP/3 GET. |
| 0-RTT | curl 8.19 cannot persist HTTP/3 tickets. quic-go session cache did. | Resume GET health 10.5 ms after 39.6 ms cold. QUIC packet type 1. |
| Three protocols | HTTP/1.1, HTTP/2, and HTTP/3 on the same loopback door. | 87-GET walk: 29/29 each protocol. Backend hop stayed HTTP/2 on 8503. |
| Partial Docker | Warehouse and isolated Review in Colima. Live door on the host. | `:8521` HTTP/2 200. Live `:8501` stays the Yahoo callback. |
| Worker default | Two workers vs one at 8 VUs. | Mixed p50 47.9 ms vs 50.0 ms. Live stays `AUCTION_API_WORKERS=1`. |
| Warehouse reads | Postgres 16.16 tuned GUCs. | `owned_copy` shelf SQL p50 2.60 ms. Page latency stayed a Python queue. |

Load used throwaway `loadtest@example.invalid`. Operator owned copies stayed 68. Isolated `:8511` stays down.

---

## Usual collector workflow

This is the day-to-day loop for the person reviewing records. First-time
machine setup is in the README **New user: working operations** section.

```mermaid
flowchart LR
    SignIn["Open https://localhost:8501<br/>Sign in with Yahoo"]
    Home["Home"]
    Records["My records<br/>bills · Discogs · condition · spend"]
    Artists["Artists to track"]
    Refresh["Keep data fresh"]
    Prices["Market prices"]
    Review["Review marketplace sales"]
    Match["Match new listings"]

    SignIn --> Home
    Home --> Records
    Home --> Artists
    Artists --> Refresh
    Home --> Refresh
    Refresh --> Prices
    Refresh --> Review
    Refresh --> Match
    Records --> Prices
```

1. Open `https://localhost:8501` and sign in with Yahoo. The callback returns
   to `/oauth2callback` on that same host.
2. Land on **Home**. The three collector doors are **My records**, **Market
   prices**, and **Keep data fresh**.
3. In **My records**, bring in copies you bought: headed eBay or Buyee import,
   Record City paste, or manual add for off-platform purchases. Confirm the
   queue, **Leave out** rows that are not yours, then fill Discogs identity
   and condition. **Spend** is the expense view for those copies.
4. In **Artists to track**, enable the artists marketplace refreshes should
   search. Japan comps come from public Yahoo closed search. eBay comes from
   the headed Chrome owner. Gripsweat is HTTP probe/import.
5. In **Keep data fresh**, start a refresh and watch each marketplace finish.
   Crawls run outside the page request. When a marketplace is done, its new
   sales must be visible in Review, not only in a side table.
6. In **Market prices**, read what those copies and other sales of the same
   pressing sold for, including what you paid when you own the sale.
7. In **Review marketplace sales**, search the full listing grid when a single
   sale needs a grade, scene, or Discogs fill.
8. In **Match new listings** (Advanced), connect newly collected listings to
   the exact physical pressing. Completeness, evidence, and pressing library
   stay in Advanced so a weekend buyer is not asked to start there.

Typical order once the shelf exists: **shelf first, then spend; refresh comps
when they are stale; then match and review.** Refresh marketplace sales does
not import personal bills. Bills come in under My records.

Streamlit on `http://127.0.0.1:8502` is the dual-run sidecar. Use
`https://localhost:8501` as the live collector door.

---

## Usual operator workflow on this Mac

This is the loop for keeping the local workspace up.

1. Start or recover the stack with `./scripts/start-local.sh`. That brings up
   Colima Docker Postgres on `127.0.0.1:5544` and the live Review door. An
   empty volume restores the newest warehouse dump.
2. Confirm `curl -sk --http1.1 https://127.0.0.1:8501/api/health` returns
   `HTTP/1.1 200`, `curl -sk --http2` returns `HTTP/2 200`, and Homebrew
   `curl --http3-only` returns `HTTP/3 200`. Wire proof is a loopback pcap:
   HTTP/1.1 is TCP 8501 with ALPN `http/1.1`; HTTP/2 is TCP 8501 with ALPN
   `h2`; HTTP/3 is UDP 8501 QUIC v1 with Initial, Handshake, 1-RTT, ALPN
   `h3`, and a decrypted HTTP/3 GET. 0-RTT is optional and is not the QUIC
   gate. The three protocols stay on that loopback bind.
3. Keep the door after Cursor quits with
   `./scripts/install_web_api_launchagent.sh`.
4. Before the first eBay refresh, sign in once in headed Chrome on
   `profiles/chrome-cdp-facerecords` with the **password**, not a passkey.
   Later refreshes start that owner off-desktop.
5. If Buyee bills are in use, sign in once on `profiles/buyee`.
6. Optional spare door: isolated Docker Review at `https://localhost:8521`.
   That copy is HTTP/2 only and talks to the same warehouse.
7. After a successful refresh, the newest dump under `output/backups/` is the
   recoverability point. `./scripts/restart-local.sh` backs up first when the
   database is up.
8. Load tests stay on throwaway `loadtest@example.invalid` and isolated ports.
   Isolated `:8511` stays down. Do not load-test the operator account.

---

## 1. Tech stack (what everything is made of)

| Layer | Choice | Why |
| --- | --- | --- |
| Language | Python 3.11+ | One runtime for scrape, parse, UI, CLI |
| Package | `auction_etl` + `web/` + `app/` | Library, live React SPA, Streamlit dual-run pages |
| Warehouse | PostgreSQL `127.0.0.1:5544/auction_warehouse` | Sole data authority |
| ORM / SQL | SQLAlchemy 2 + Alembic | Engines, migrations, raw SQL where needed |
| UI | Host Caddy HTTP/1.1+HTTP/2+HTTP/3 + React/FastAPI Hypercorn; Streamlit sidecar `:8502`; Docker Review `:8521` | Operator UI on HTTPS localhost:8501 |
| Docker | Colima warehouse + isolated Review images | Live Review, Streamlit, refresh, and headed Chrome stay host processes |
| Auth | Yahoo OIDC (Authlib) | Identifies the collector; does not scrape Yahoo Auctions |
| Browser | Playwright + real Google Chrome (`channel=chrome`) | Headed only; eBay/Buyee block true headless |
| HTTP | httpx / BeautifulSoup / lxml | Yahoo JP public HTTPS + `__NEXT_DATA__`; Gripsweat; Buyee HTTPS when WAF allows |
| Discogs | Discogs API client in `discogs_client` | Pressing identity after ingest |
| FX | `auction_etl.services.fx` + `scripts/update_auction_fx.py` | Local→USD |
| Jobs | `ops.refresh_*` tables + `run_latest_auction_refresh.py` | Durable refresh outside HTTP |
| Local DB host | Colima + `compose.auction-etl.yml` (`auction-etl-db-1` on `:5544`) | Recreated by `./scripts/start-local.sh` |
| Backups | `scripts/backup-auction-warehouse.sh` + `local_warehouse_backup` | Newest-only dump under `output/backups/`; indexes.tsv + ANALYZE enforce |

**Not in the data plane:** Vercel, Railway, Neon (shells / history only).

### How a typical function is shaped

1. **Parse / classify** — pure functions over HTML or title text (`parsers/`, `classifiers/media.py`).
2. **Service** — DB read/write with SQLAlchemy `text()` or small helpers (`services/*`).
3. **Script / owner** — long-lived process (Buyee/eBay Chrome) or one-shot CLI.
4. **Page** — React or Streamlit calls services; never crawls marketplaces inside a click.

Identity is always **`(marketplace, listing_id)`**. Money and media ride on that key.

---

## 2. Backend layout

```text
web/                          Live React Collector Review
  src/pages/HomePage.tsx      Collector doors
  src/pages/CollectionPage.tsx My records / spend
  src/pages/ReviewPage.tsx    Marketplace sales grid
  src/pages/RefreshPage.tsx   Keep data fresh
app/                          Streamlit dual-run pages
  collector_review.py         Review marketplace sales
  pages/17_My_Collection.py   Shelf / Acquisition / Spend views
  app/collection_spend_view.py Spend line charts + platform filter
  pages/3_Latest_Auction_Refresh.py
auction_etl/
  browser/                    Chrome owner clients, defaults
  classifiers/                Media / lot / magazine rules
  parsers/                    Yahoo JP, Buyee, eBay HTML → structured fields
  services/
    warehouse.py              Upsert auctions
    yahoo_jp_ingest.py        Yahoo Auctions + フリマ novelty ingest
    sold_item_overlap.py      eBay ↔ Gripsweat same listing + OBO USD
    discogs_identity.py       Search keys, aliases, catalog fold
    discogs_fill.py           Assign pressings
    collection_*              My collection intake / bills / charts
    purchase_ingest_*         Headed Buyee packages / eBay purchase history
    local_warehouse_backup.py Latest dump, prune, worker sandbox scrub
  reporting/                  Review dataset integration
scripts/
  start-local.sh              Colima + db create/restore + Caddy/Hypercorn Review
  run_collector_front.sh      Host Hypercorn :8503 then Caddy :8501
  run_caddy.sh                Host TLS door, HTTP/1.1, HTTP/2, and HTTP/3
  run_web_api.py              Hypercorn FastAPI + React
  restart-local.sh            Backup first (if DB up), then start-local
  backup-auction-warehouse.sh RP-style dump + indexes.tsv + newest-only prune
  enforce-local-warehouse-tuning.sh
  run_latest_auction_refresh.py
  run_ebay_owner.py / ensure_ebay_owner.py
  run_buyee_owner.py / ensure_buyee_owner.py
  verify_yahoo_jp_scrape.py / smoke_yahoo_jp_ingest.py
  acquire_ebay_structured.py
```

---

## 3. Functionalities (what the product does)

| Area | What the operator gets |
| --- | --- |
| **Review** | Search/filter sales; grades; Discogs fill; scenes; bulk lots |
| **My collection** | Views: **Shelf** (inventory), **Acquisition** (import), **Spend** (line charts + platform filter + expense table). Headed Buyee/eBay import; Record City bulk; Discogs fill |
| **Latest refresh** | Kick / watch eBay+Gripsweat+Yahoo Auctions+Yahoo フリマ (Buyee optional) |
| **Tracked artists** | Scope which artists drive eBay/Gripsweat/Yahoo JP search |
| **Pressing library** | Reference pressings, evidence, matrices |
| **Analytics** | Sales by pressing / readiness |
| **FX / doctor** | USD values; warehouse health |

---

## 4. Marketplace scrape — high level

### Shared pattern

1. **Acquire** HTML or structured cards (browser or HTTPS).
2. **Store** raw evidence (`raw.page` and/or staging).
3. **Parse** into listing identity + money + media hints.
4. **Upsert** listing facts — eBay/Buyee/Yahoo → `warehouse.auction`; Gripsweat search → `gripsweat_sale` **then** promote Gripsweat-only rows into `warehouse.auction` so Review can show them.
5. **Publish visibility** (`account.auction_listing`) + collector features so **Review marketplace sales** updates.
6. **Enrich** (optional detail crawl, Discogs, FX).
7. **Never delete** a baseline identity without an explicit prune path.

### Browser ownership recovery

| Marketplace | Primary browser/session path | Failure signal | Recovery |
| --- | --- | --- | --- |
| **eBay** | Persistent headed Google Chrome CDP owner rooted at `profiles/chrome-cdp-facerecords`; `storage_state` is secondary. Successful refresh shuts the owner down so blank Chrome does not linger; the next refresh starts it again. | Akamai challenge / sign-in / stale jar | Start `scripts/ensure_ebay_owner.py`; if blocked, gracefully shut down the off-desktop owner through its socket, wait for its PID to exit, then restart with `AUCTION_CHROME_VISIBLE=1` and clear the challenge in the same profile. |

Callers without `AUCTION_EBAY_CDP_URL` (refresh, crawl, purchase import)
ask the owner socket for its health `cdp_url` and attach over CDP when the
owner is healthy. The jar fallback only opens an ephemeral headed context
seeded from `storage_state`; it never launches or writes cookies into
`profiles/chrome-cdp-facerecords`. **Import eBay purchases** moves the owner
window on-screen while it waits for sign-in and parks it again afterwards;
without an owner it warns about a missing or stale jar and opens Chrome for
sign-in instead of failing.

An already-running healthy owner is reused, so setting
`AUCTION_CHROME_VISIBLE=1` alone cannot move it on-screen. Use this exact
visible-recovery sequence:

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

### Yahoo Auctions (`yahoo_auction`)

- **Path:** public HTTPS closed search + item detail; parse `__NEXT_DATA__` (`parsers/yahoo_auction.py`).
- **Ingest:** `yahoo_jp_ingest` with novelty watermark (stop when a page is all already-seen ids).
- **Money:** JPY; page size default 100.
- **Identity:** Yahoo auction id digits. When the same id also exists on フリマ, **auction wins**.

### Yahoo フリマ (`yahoo_fleamarket`)

- **Path:** public HTTPS closed **search only** (item detail bursts trip host 429).
- **Ingest:** same novelty service; skips listing ids already stored as `yahoo_auction`.
- **Money:** JPY from search cards (`endTime` ranking; `taxFlag` when present).
- **Soft state:** `rate_limited` is not a hard job failure — pause and continue later.

### Buyee (optional / legacy)

- **Owner:** long-lived headed Chrome with Buyee login cookies.
- **Primary path:** authenticated HTTPS closed-watchlist crawl.
- **Fallback:** when AWS WAF serves a challenge page, the owner browser opens the item (~15–27s inter-arrival per listing in measured runs).
- **Money:** JPY hammers; tax-inclusive 10/110 when the bill says so.
- **Identity:** Buyee item id (letter + digits or digits).
- **Default:** UI multisource refresh passes `--skip-buyee-detail` so WAF headed detail does not dominate wall clock. Japan comps for Review prefer Yahoo JP (ADR 2026-11-19).

### eBay

- **Owner:** persistent headed Google Chrome CDP owner rooted at `profiles/chrome-cdp-facerecords`; `storage_state` is secondary.
- **Acquire:** tracked-artist completed/sold search (`LH_Sold=1`, `LH_Complete=1`, `_sop=13`).
- **Import:** structured raw page → parse → warehouse.
- **Formats:** Auction, Fixed, **OBO** (`FIXED_PRICE_OBO`). On OBO, the card often shows the *ask*; accepted hammer may be missing until Gripsweat fills it.
- **Recovery:** reuse the owned profile. If blocked off-desktop, use the graceful socket shutdown, wait, and visible restart sequence above; then clear the challenge in that same profile instead of repeatedly rotating jars.
- **Window:** headed is required. Prefer off-desktop placement so scrape does not steal the operator’s focus (`AUCTION_CHROME_VISIBLE=1` forces on-screen for recovery).

### Gripsweat

- **Path:** HTTP probe/import of artist search pages (no persistent Chrome owner) → `warehouse.gripsweat_sale`.
- **Review display:** every refresh then **promotes** Gripsweat-only sales into `warehouse.auction` (`gripsweat_publish.upsert_gripsweat_auctions_for_review`) and publishes `account.auction_listing`, so **Review marketplace sales** shows them. “No new item keys” only means the id was already in `gripsweat_sale` — it must not skip this auction publish step.
- **Role:** archive of the same eBay sale; **official transaction-day USD** on duplicates. Listing ids that already exist on eBay stay on eBay (seller name lives there).
- **OBO:** Gripsweat is the source of truth for the *accepted* price when eBay only stored the ask (`sold_item_overlap.gripsweat_should_stamp_obo_hammer`).

### Refresh orchestration

`scripts/run_latest_auction_refresh.py` runs Buyee → eBay → Gripsweat (**sale import + auction promote for Review**) → Yahoo Auctions → Yahoo フリマ → features/reclassify → FX → doctor → new-only export → backup. Progress lives in `ops.refresh_job` / `refresh_marketplace` / `refresh_event`. UI planned sources (5): `ebay`, `gripsweat`, `yahoo_auction`, `yahoo_fleamarket`, `buyee`. Each marketplace that finishes must leave identities visible in **Review marketplace sales** (`warehouse.auction` + account visibility), not only in a side table.

**Daily lookback:** `--lookback-days` (default 3) computes
`max(ended_at|sold_at) - N days` in PostgreSQL via `refresh_lookback.py`.
Gripsweat probe/audit and Yahoo JP stop paging once a page is at/before that
floor so daily refresh does not walk archives back to 2014. Empty warehouses
return no cutoff (bootstrap still allowed). eBay keeps newest-first known-ID
stop; Buyee watchlist is inherently recent-closed.

Measured phase and HTTP percentiles: [`superpowers/specs/2026-11-19-performance-percentiles.md`](superpowers/specs/2026-11-19-performance-percentiles.md).

### C4 — Level 1 Context

```mermaid
C4Context
    title Auction ETL — system context (five marketplaces)

    Person(collector, "Collector / operator", "Tracks artists; reviews comps; runs refresh")

    System(etl, "Auction ETL", "Acquire → parse → warehouse → Review / Analytics / My collection")

    System_Ext(ebay, "eBay", "Completed/sold search")
    System_Ext(grip, "Gripsweat", "eBay archive / official USD")
    System_Ext(yahoo_auc, "Yahoo!オークション", "Public closed Japan auctions")
    System_Ext(yahoo_flea, "Yahoo!フリマ", "Public closed Japan flea sales")
    System_Ext(buyee, "Buyee", "Closed watchlist + bills (JPY)")
    System_Ext(discogs, "Discogs", "Pressing identity")
    System_Ext(fx, "FX rates", "Local → USD")

    Rel(collector, etl, "HTTPS localhost:8501")
    Rel(etl, ebay, "Headed Chrome sold crawl")
    Rel(etl, grip, "Probe / pagination audit")
    Rel(etl, yahoo_auc, "HTTPS novelty + lookback")
    Rel(etl, yahoo_flea, "HTTPS search-only + lookback")
    Rel(etl, buyee, "Headed owner watchlist")
    Rel(etl, discogs, "API")
    Rel(etl, fx, "Stamp USD")
```

### C4 — Level 2 Containers

```mermaid
C4Container
    title Auction ETL — containers

    Person(collector, "Collector")

    Container_Boundary(etl, "Auction ETL") {
        Container(caddy, "Host Caddy", "HTTPS :8501", "TLS 1.3 HTTP/1.1 + HTTP/2 + HTTP/3 door")
        Container(ui, "Host Hypercorn + React/FastAPI", "h2c :8503", "Home, Review, Refresh, Artists, My collection")
        Container(streamlit, "Host Streamlit sidecar", "HTTP :8502", "Legacy dual-run UI")
        Container(dockerReview, "Docker Review", "HTTPS :8521", "Isolated Caddy + Hypercorn copy")
        Container(refresh, "Host refresh runner", "run_latest_auction_refresh.py", "Five-marketplace orchestration + ops.*")
        Container(services, "auction_etl services", "Python", "yahoo_jp_ingest, refresh_lookback, warehouse, collection_*")
        Container(parsers, "Parsers", "Python", "Yahoo / Buyee / eBay / Gripsweat HTML → fields")
        ContainerDb(db, "Docker PostgreSQL", "127.0.0.1:5544", "warehouse + account + ops")
    }

    System_Ext(markets, "Marketplaces", "eBay, Gripsweat, Yahoo Auctions, Yahoo フリマ, Buyee")

    Rel(collector, caddy, "HTTPS HTTP/1.1 or HTTP/2 or HTTP/3")
    Rel(caddy, ui, "h2c HTTP/2")
    Rel(collector, dockerReview, "Isolated HTTPS HTTP/2")
    Rel(collector, streamlit, "Legacy dual-run")
    Rel(ui, db, "Read/write review + shelf")
    Rel(dockerReview, db, "Same warehouse")
    Rel(ui, refresh, "Enqueue / observe")
    Rel(refresh, services, "Ingest + lookback cutoffs")
    Rel(services, parsers, "Parse raw pages")
    Rel(refresh, markets, "Scrape newest-first")
    Rel(services, db, "Upsert (marketplace, listing_id)")
```

### C4 — Level 3 Collector Review components

```mermaid
flowchart TB
    SPA["React SPA"]
    Auth["auth / signed cookies"]
    Review["review · match · artists"]
    Collection["collection"]
    Analytics["analytics · library · pages"]
    RefreshAPI["refresh enqueue"]
    Services["auction_etl services"]
    DB[("PostgreSQL")]

    SPA --> Auth
    Auth --> Review
    Auth --> Collection
    Auth --> Analytics
    Auth --> RefreshAPI
    Review --> Services
    Collection --> Services
    Analytics --> Services
    RefreshAPI --> Services
    Services --> DB
```

### C4 — Level 3 Refresh components

```mermaid
flowchart TB
    subgraph refresh["run_latest_auction_refresh.py"]
      LB["refresh_lookback<br/>max(ending) − N days"]
      B["Buyee watchlist ± detail"]
      E["eBay incremental newest-first"]
      G["Gripsweat probe → audit<br/>--min-sold-at floor"]
      YA["yahoo_auction novelty + lookback"]
      YF["yahoo_fleamarket search-only + lookback"]
      POST["features → reclassify → FX → doctor"]
    end
    DB[("PostgreSQL")]
    LB --> B
    LB --> E
    LB --> G
    LB --> YA
    LB --> YF
    B --> DB
    E --> DB
    G --> DB
    YA --> DB
    YF --> DB
    YF --> POST
    POST --> DB
```

---

## 5. Classic question: site layout changes

When Yahoo JP, Buyee, eBay, or Gripsweat changes markup, symptoms are empty parses, zero new rows, WAF/challenge pages, or 429s.

| Site | What usually breaks | How we counter |
| --- | --- | --- |
| **Yahoo Auctions** | `__NEXT_DATA__` shape / closed-search query params | Fixtures under `tests/fixtures/yahoo_auction/`; parsers only; novelty stop; verify with `verify_yahoo_jp_scrape.py` |
| **Yahoo フリマ** | Search card JSON; detail 429 under burst | Search-only ingest; skip auction-overlap ids; treat sticky 429 as soft `rate_limited` |
| **Buyee** | Watchlist card CSS / item detail DOM; WAF interstitial | Keep HTTPS selectors in `parsers/buyee.py` + crawl scripts; fail closed on challenge HTML; fall back to headed owner for those listing ids; store raw HTML so selectors can be re-tuned offline |
| **eBay** | Sold-card structure, CAPTCHA, Akamai 403 on page 2+ | Reuse the persistent headed CDP owner; clear challenges in its owned profile; treat `storage_state` as secondary; keep page-1 results if later pages 403; never switch to true headless |
| **Gripsweat** | Search result DOM / item URL shape | Probe scripts + `gripsweat_original_listing_id` URL parsers; compare against known eBay ids; re-run probe only after fixture HTML is updated |

**Playbook when a site moves:**

1. Capture a failing raw page into `logs/` or fixtures.
2. Write a failing parser/unit test against that HTML.
3. Adjust selectors / money regex only.
4. Re-run refresh for that marketplace; confirm new identities increase and baseline keys are not deleted.
5. Note the incident in [`RUNBOOK.md`](RUNBOOK.md).

Do **not** “fix” scrape failures by enabling headless or by pointing cloud hosts at the local DB.

---

## 6. Same listing, OBO, and same title

### Same listing (Yahoo Auctions ↔ Yahoo フリマ)

- Same numeric listing id can appear on both Yahoo surfaces.
- **Ingest:** flea skip set includes auction ids already in warehouse.
- **UI:** Review drops fleamarket rows that share an id with auction (`drop_overlapping_yahoo_jp_rows`); auction wins.

### Same listing (eBay ↔ Gripsweat)

- Same numeric id in `ebay.com/itm/{id}` and Gripsweat’s original listing id.
- **UI:** Review keeps the **eBay** row (`drop_overlapping_gripsweat_rows`); Gripsweat-only rows stay if there is no eBay twin.
- **Money:** For `FIXED_PRICE_OBO`, if eBay hammer ≈ ask, stamp Gripsweat sold USD as the hammer (`apply_gripsweat_official_usd` / `stamp_gripsweat_obo_hammers`). Otherwise Gripsweat is a USD *reference* only.

### OBO (best offer)

- eBay parse sets `auction_format = FIXED_PRICE_OBO` when the card is offer-based.
- Gripsweat often shows struck ask + accepted price → that accepted amount is the sale.
- Acquisition charts label this **OBO**.

### Same title already in the warehouse

- Warehouse key is **listing id**, not title. Two sales of the same album are two rows (correct for market history).
- Discogs matching folds title/artist aliases via `canonical_title_key` / `canonical_artist_key` so identity fill does not invent a second pressing for “鄧麗君” vs “Teresa Teng”.
- **My collection:** same **catalog** (folded) or same **canonical title** (+ artist) can inherit Discogs identity — including `matrix_number` already stored from the Discogs API — across copies without another HTTP call; condition stays per copy.
- Leftover shelf copies: best-effort catalog from listing title, seller description labels (`Catalog number` / `品番` / `Product number`), or a known album map; then **one** Discogs search auto-applies only when the hit is unique. Label-only tokens like `CBS/SONY` are not catalogs.
- Do not collapse two different listing ids into one auction row because titles match — that would destroy provenance.

---

## 7. My collection intake (not marketplace scrape)

User-facing name is **My Collection**. Code may say “shelf” (`collection_shelf`); that is the owned-copy list inside My Collection, not a separate product.

1. **Preferred:** headed import on My collection  
   - **Buyee packages** — Package Information / Delivery discovers package keys, then automatically fetches each `https://buyee.jp/mybaggages/pdfoutput/{K…}?lang=default` PDF (scrape-style). Multi-item packages stay N copies.  
   - **eBay purchases** — `/mye/myebay/purchase` via the live persistent CDP owner rooted at `profiles/chrome-cdp-facerecords`; the storage-state jar is secondary fallback state.
2. **Fallback:** drop Buyee invoice PDF / eBay order HTML / Record City text / screenshots.
3. **Manual add stays first-class** — Facebook / private / off-platform buys that never appear in Buyee·eBay·Record City history are entered by hand; automation must not replace that path.
4. `collection_import` parses purchases (Buyee PDF charges, Record City bulk lines + shared shipping split, eBay order details).
5. Confirm queue: **Leave out** / **Leave out all pending** delete unrelated rows without writing the collection; **Dismiss package/order** skips them on later headed runs (`~/.auction-etl/runtime/purchase-ingest/`).
6. `collection_shelf` classifies: match existing sale, new copy of known catalog, or owned_copy stub.
7. Bills → `collection_bill` / `collection_bill_line` (yen charges; landed uses FX).
8. Anatomy + optional Discogs; acquisition charts fold artists and package shapes.

### Record City bulk invoice

One paste with many `1 LP JP￥… (CATALOG) (lineId)` lines plus `[Shipping]` / `[Invoice Total]` becomes one confirm row per line. Item yen stays on the copy; shipping is split by item weight so shares sum to the invoice shipping. Leave out any line that is not yours.

### Local recoverability

`./scripts/start-local.sh` starts or **creates** Colima + `auction-etl-db-1`. An empty volume **must** restore the latest `output/backups/auction-warehouse-*/5544-auction_warehouse.dump`, then Alembic + `enforce-local-warehouse-tuning.sh` (ANALYZE). Successful refresh and new shelf copies trigger a best-effort backup; only the newest backup folder is kept.

---

## 8. Database map (one DB)

Schemas that matter day to day:

| Schema | Purpose |
| --- | --- |
| `raw` | Captured pages |
| `warehouse` | Auctions, Gripsweat, pressings, collector overlays, bills |
| `account` | Tracked artists, visible listing scope |
| `ops` | Refresh job state |

Important `warehouse` tables: `auction`, `auction_detail`, `gripsweat_sale`, `release_family`, `pressing_identity`, `auction_pressing_assignment`, `auction_collector`, `owned_copy`, `collection_bill`, `collection_bill_line`.

---

## 9. Frontend performance contracts

Live Collector Review is the React SPA behind Caddy and Hypercorn. The
Streamlit sidecar still re-runs the whole script on interaction. The browser
“Running”
accessibility status stays up until that run finishes — so Review first paint
is dominated by Python over the kept pile, not by SQL (~0.5s).

1. **Reload services only when files change** (mtime gate) — not on every click.
2. **Cache warehouse loads** with a multi-minute TTL (`load_records` ttl=180);
   fold media chips, local identity, and recent-activity into that cache.
3. **Do not clear that cache on every Save** — overlay the changed row via
   session patches (`REVIEW_SAVE_PATCHES_KEY`). Clear only on Reload, refresh
   catch-up, or Discogs identity writes.
4. **Keep the listing editor in one `@st.fragment`** so media/grade typing does
   not remount AgGrid. Intentional writes (Use this, Save, Mark matched) still
   `st.rerun(scope="app")` so session patches paint Status ✓/✎ on the table.
   Coerce patch values to column dtypes (year must be numeric, not `'1980'`).
   Do not nest a second fragment around only the form.
5. **Filter tracked artists before** pressing / prepare / title classification
   so those passes see ~2k rows, not the full join.
6. **Stable AgGrid keys** unless the underlying row set changed (never put
   selection revision in the key).
7. **One `st.rerun()` per intentional write**, not nested double-reruns.
8. **Scrape Chrome off-desktop** so refresh does not fight the UI for focus/CPU.
9. **Save toasts** name the sale for humans (`Buyee, 17 cassette lot` or
   platform + matrix/catalog/title) — never lead with the raw listing id.

---

## 10. Rate limits (concrete)

Hosts punish bursts. Treat every limit as a **soft pause**, not a hard job failure.

| Surface | Steady-state pace | Hard signal | What we do |
| --- | --- | --- | --- |
| **Discogs API** (key+secret or token) | Client default **1.05s** between calls (~57/min under the authenticated **60/min** ceiling). Unauthenticated falls back to **3.2s**. User-Agent `auction-etl/1.0`. | HTTP **429** | One backoff (`Retry-After` or ~2s), then `DiscogsRateLimitError` — no retry storm. Shelf **Fill same catalogs & titles** stops the batch and leaves ambiguous rows for manual Look up. |
| **Yahoo フリマ** | Closed **search-only** ingest; novelty watermark stops paging. | Detail **429** (sticky, often **≥7–15 min** host-wide after detail bursts) | Never crawl flea item detail in refresh. Mark marketplace `rate_limited` / soft skip; continue eBay / Gripsweat / Yahoo Auctions. |
| **Yahoo Auctions** | Public HTTPS closed search + detail (`__NEXT_DATA__`); ~1.5s p50 detail is fine when paced. | Occasional 429 under parallel hammering | Novelty stop; verify with `verify_yahoo_jp_scrape.py`. |
| **Buyee** | HTTPS watchlist when WAF allows; headed owner fallback **~15–27s** inter-arrival per listing in measured runs. UI multisource defaults `--skip-buyee-detail`. | AWS WAF challenge HTML | Fail closed on challenge; headed owner for those ids only. |
| **eBay** | Persistent headed Google Chrome CDP owner rooted at `profiles/chrome-cdp-facerecords` (not headless); `storage_state` is secondary. | Bot wall / empty parse | Reuse the owned profile; do not homepage-warmup or “fix” with Chromium headless. |
| **Gripsweat** | HTTP probe/import of artist search pages (no Chrome owner). | Throttle / empty pages | Soft skip; promote existing `gripsweat_sale` rows into Review as usual. |

**My collection Discogs fill:** same-catalog / same-title siblings reuse an accepted pressing (including matrix) with **no** HTTP. Leftovers get at most **one** Discogs search each, and only auto-apply when the hit locks to a single release (catalog lock or unique title match). Seller description labels (`Catalog number`, `品番`, `Product number`) feed the catalog token before free-text guessing.

**My collection Spend view:** week/month/year **line** charts (no shaded area); platform radio = All platforms or one of eBay / Buyee / Record City; expense table stays on this view, not the Shelf grid.

Companion ops: [`RUNBOOK.md`](RUNBOOK.md) (フリマ 429). Discogs auth notes: `docs/superpowers/specs/2026-09-22-discogs-pressing-fill-design.md`.

---

## 11. Local authority reminder

- DB: `DATABASE_URL=postgresql+psycopg://auction:auction@127.0.0.1:5544/auction_warehouse`
- UI: `https://localhost:8501` with mkcert TLS, host Caddy HTTP/1.1, HTTP/2, and HTTP/3
- Isolated Docker Review: `https://localhost:8521` HTTP/2
- Streamlit sidecar: `http://127.0.0.1:8502`
- GitHub is the promotion boundary; cloud must not attach to loopback Postgres
- Specs: `docs/superpowers/specs/2026-11-21-local-recoverability-design.md`, `2026-11-21-headed-purchase-ingest-design.md`, `2026-11-21-recordcity-bulk-invoice-design.md`, `2026-11-21-discogs-title-match-design.md`
