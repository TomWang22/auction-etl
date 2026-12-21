# Local warehouse load and server breakpoint (measured)

Generated: `2026-12-18`
Account under test: throwaway `loadtest@example.invalid` (`ab787df9-8089-5b2e-8454-989c56a46a87`).
Operator collection stayed at 68 owned copies / 16,192 collector rows. Live Collector Review on HTTPS `localhost:8501` was not load-tested.

Nearest-rank percentiles. **No interpolation.** Rank = `ceil(p/100 * n)`. **p100 = max observed**. When `ceil(p/100 * n) = n`, that percentile is the same sample as p100.

## Current server

| Piece | What is actually running |
| --- | --- |
| Collector Review | Caddy `:8501` → Hypercorn `scripts/run_web_api.py --http` on `127.0.0.1:8503` |
| Reverse proxy | Caddy, HTTP/1.1, HTTP/2, and HTTP/3 to the browser, HTTP/2 cleartext (`h2c`) to Hypercorn |
| TLS | mkcert localhost cert terminated by Caddy, **TLSv1.3** |
| HTTP | **HTTP/1.1**, **HTTP/2**, and **HTTP/3** on `:8501`. Caddy → Hypercorn hop `:8503` stays **HTTP/2** h2c |
| App handlers | FastAPI **sync** `def` routes (`shelf`, `acquisition`, `review`, `match`, …). Default is one Hypercorn worker. |
| Cache | In-process `lru_cache` / dict caches. No Redis, no Lua. |
| DB pool | SQLAlchemy default (`pool_size=5`, `max_overflow=10`) per worker process |
| Postgres | 16.16 Alpine in Colima `auction-etl-db-1`, published `127.0.0.1:5544` |
| Postgres knobs (after 2026-12-18 tune) | `max_connections=100`, `shared_buffers=256MB`, `work_mem=16MB`, `effective_cache_size=2GB`, `random_page_cost=1.1`, `effective_io_concurrency=200` |
| Load copy | 2026-12-18 breakpoint used isolated HTTPS `:8511`. Later v2 k6 used isolated `:8512` → Hypercorn `:8513`. Isolated `:8511` stays down. Throwaway session cookie only |

The 2026-12-18 breakpoint was one machine and one Python process. The limit was queueing inside that process, then Postgres. Extra collectors can raise `AUCTION_API_WORKERS` before adding Redis. A 20 Dec 2026 isolated k6 on this Mac did not beat one worker at 8 VUs, so the live default stays at one worker.

## How the limit was measured

k6 classic VU ramp on the isolated HTTPS API:

1. **Plateau holds** at 1, 4, 8, 16, 24, 32, 48, 64 VUs. Each VU loops health → shelf → acquisition → review → match.
2. **Breakpoint ramp** 1 → 160 VUs. Each VU loops health, me, shelf, acquisition, spend, stats, review, facets, sales, match, library, artists.

Timeout 20 s. Percentiles below are nearest-rank from every completed `http_req_duration` sample.

## Breakpoint

| Observation | Measured |
| --- | --- |
| Idle 1 VU (plateau) | mixed p50 **66.8 ms**, shelf p50 **145.6 ms**, health p50 **1.6 ms**, 0 fail |
| Usable concurrency | through **8 VUs**: shelf p50 **268 ms**, health p50 **1.4 ms** |
| Tail already broken | **16 VUs**: mixed p99 **13.9 s**, shelf p99 **10.7 s** |
| Interactive break | **24 VUs**: mixed p50 **1.01 s**, shelf p50 **1.88 s**, first 20 s timeout |
| Process queueing | **48 VUs**: health p50 jumps from ~1.5 ms to **321 ms** — even `/api/health` waits behind sync work |
| Hard saturation | **64 VUs**: mixed p50 **4.64 s**, shelf p50 **6.52 s**, health p50 **1.71 s**, timeouts |
| Ramp to 160 VUs | 3,838 completed requests, **0 HTTP errors**, mixed p50 **1.90 s**, p99 **14.6 s**, p100 **19.6 s**; 143 iterations interrupted on ramp-down because requests were still in flight |
| Isolated API CPU | up to **95%** of one core; RSS up to **468 MB** |
| Process death | none. `:8511` and live `:8501` both returned health 200 after the ramps |

The server stays up. Past ~16–24 concurrent collector page loops it stops being interactive. Past ~48 VUs the event loop is so busy that a 1 ms health check takes hundreds of milliseconds. HTTP 200s continue until the 20 s client timeout.

### Plateau hold by VU (ms, nearest-rank)

| VUs | n | mixed p50 | mixed p95 | mixed p99 | mixed p99.9 | mixed p100 | shelf p50 | shelf p99 | health p50 | match p50 | fails |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 125 | 66.77 | 796.1 | 847.3 | 896.6 | 896.6 | 145.6 | 185.2 | 1.624 | 785.9 | 0 |
| 4 | 174 | 137.3 | 2044.3 | 2466.9 | 2473.4 | 2473.4 | 216.4 | 307.1 | 1.574 | 1941.9 | 0 |
| 8 | 173 | 186.6 | 4080.0 | 8435.6 | 8976.6 | 8976.6 | 268.2 | 362.9 | 1.424 | 2895.0 | 0 |
| 16 | 189 | 322.5 | 11045.7 | 13890.2 | 17501.2 | 17501.2 | 430.2 | 10734.4 | 1.452 | 5125.0 | 0 |
| 24 | 190 | 1012.4 | 12846.2 | 14066.4 | 20001.1 | 20001.1 | 1884.6 | 20001.1 | 1.493 | 11964.9 | 1 |
| 32 | 184 | 1712.9 | 13336.3 | 15006.2 | 15900.9 | 15900.9 | 3304.8 | 11647.2 | 1.450 | 11006.9 | 0 |
| 48 | 229 | 2766.9 | 16001.6 | 18323.9 | 20001.6 | 20001.6 | 4705.2 | 17008.6 | 321.4 | 13432.6 | 1 |
| 64 | 255 | 4642.2 | 15759.4 | 17410.6 | 20001.6 | 20001.6 | 6515.4 | 16347.4 | 1714.9 | 13543.1 | 2 |

Plateau mixed sample n=1,519 so p99.99 / p99.999 / p99.9999 collapse to p100 (**20,001.6 ms**, the timeout).

### Ramp 1→160 VUs by concurrent VU (ms)

| VUs ≤ | n | mixed p50 | mixed p99 | mixed p99.9 | mixed p100 | shelf p50 | health p50 |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 54 | 58.06 | 854.4 | 854.4 | 854.4 | 153.6 | 1.475 |
| 4 | 185 | 77.84 | 1823.3 | 2173.2 | 2173.2 | 197.7 | 1.689 |
| 8 | 182 | 112.4 | 2838.3 | 4917.6 | 4917.6 | 246.3 | 1.567 |
| 16 | 251 | 142.4 | 8391.6 | 10688.4 | 10688.4 | 308.4 | 1.068 |
| 24 | 313 | 359.3 | 11859.6 | 12278.0 | 12278.0 | 661.5 | 0.953 |
| 32 | 330 | 574.5 | 12585.3 | 13453.8 | 13453.8 | 1385.8 | 3.298 |
| 48 | 317 | 1188.6 | 13531.3 | 15947.9 | 15947.9 | 2207.1 | 41.55 |
| 64 | 374 | 1802.3 | 14862.5 | 19351.4 | 19351.4 | 3534.0 | 678.8 |
| 80 | 334 | 3133.7 | 14664.8 | 15899.0 | 15899.0 | 4230.7 | 1232.6 |
| 96 | 344 | 3465.2 | 15605.0 | 16431.0 | 16431.0 | 5070.4 | 1498.3 |
| 128 | 454 | 3842.2 | 15564.9 | 19587.9 | 19587.9 | 5007.4 | 1874.3 |
| 160 | 700 | 5567.2 | 16536.3 | 19011.3 | 19011.3 | 6677.8 | 2999.7 |

### Ramp endpoints, all VUs mixed (ms)

| Endpoint | n | p50 | p90 | p95 | p99 | p99.9 | p99.99 | p100 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `acquisition` | 361 | 2364.7 | 6509.7 | 7388.2 | 9500.4 | 11078.8 | 11078.8 | 11078.8 |
| `artists` | 247 | 1777.6 | 5844.3 | 7129.1 | 8782.6 | 10642.1 | 10642.1 | 10642.1 |
| `facets` | 298 | 2299.3 | 6220.3 | 6899.2 | 10150.7 | 10287.5 | 10287.5 | 10287.5 |
| `health` | 390 | 870.8 | 3246.9 | 3683.8 | 4480.7 | 5897.2 | 5897.2 | 5897.2 |
| `library` | 251 | 1883.8 | 6089.7 | 7309.1 | 9657.2 | 9961.0 | 9961.0 | 9961.0 |
| `match` | 260 | 9248.9 | 15167.4 | 16373.4 | 19011.3 | 19587.9 | 19587.9 | 19587.9 |
| `me` | 390 | 358.2 | 1594.7 | 1973.6 | 2975.7 | 3820.3 | 3820.3 | 3820.3 |
| `review` | 310 | 2257.6 | 6385.4 | 7416.6 | 9068.5 | 10266.3 | 10266.3 | 10266.3 |
| `sales` | 282 | 2131.8 | 6265.1 | 7705.6 | 9643.5 | 10772.5 | 10772.5 | 10772.5 |
| `shelf` | 378 | 3757.0 | 7524.1 | 8624.6 | 10761.2 | 13184.5 | 13184.5 | 13184.5 |
| `spend` | 345 | 2534.6 | 6339.9 | 7410.3 | 8666.4 | 10253.9 | 10253.9 | 10253.9 |
| `stats` | 326 | 2316.1 | 6494.2 | 7086.9 | 7948.1 | 9170.3 | 9170.3 | 9170.3 |

All ramp HTTP: n=3838 p50 1897.1 p99 14588.5 p99.9 18487.3 p99.99 19587.9 p100 19587.9.

Match queue is the slowest page under load (p50 9.2 s on the 160-VU ramp). Shelf is next.

## Every table, real-user read (ms)

Each path ran **n=10,000** timed queries after 20 warmups, 4 concurrent clients, against the live warehouse. Load-test account for account-scoped reads. Empty tables still execute the user-shaped `SELECT` and are marked 0 rows.

With n=10,000, nearest-rank p99.9 and p99.99 are distinct samples. p99.999 and p99.9999 equal p100.

| Table | User case | rows | n | p50 | p90 | p95 | p99 | p99.9 | p99.99 | p99.999 | p100 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `account.artist_marketplace` | artist marketplace map | 12 | 10000 | 0.504 | 0.640 | 0.808 | 1.137 | 1.521 | 2.486 | 3.261 | 3.261 |
| `account.auction_listing` | visible listings for load-test account | 16894 | 10000 | 1.201 | 1.383 | 1.453 | 1.657 | 2.902 | 13.81 | 14.60 | 14.60 |
| `account.marketplace_connection` | marketplace connections | 0 | 10000 | 0.504 | 0.649 | 0.832 | 1.144 | 1.632 | 8.707 | 19.39 | 19.39 |
| `account.tracked_artist` | tracked artists | 3 | 10000 | 0.483 | 0.625 | 0.753 | 1.110 | 1.415 | 1.999 | 2.905 | 2.905 |
| `identity.account` | load-test account row | 2 | 10000 | 0.494 | 0.675 | 0.878 | 1.186 | 2.197 | 11.15 | 14.42 | 14.42 |
| `identity.account_member` | membership | 2 | 10000 | 0.474 | 0.620 | 0.779 | 1.133 | 2.041 | 7.898 | 18.51 | 18.51 |
| `identity.app_user` | load-test user | 2 | 10000 | 0.454 | 0.588 | 0.701 | 1.107 | 1.722 | 4.352 | 8.115 | 8.115 |
| `public.alembic_version` | schema version | 1 | 10000 | 0.473 | 0.566 | 0.615 | 0.843 | 1.545 | 2.769 | 2.982 | 2.982 |
| `warehouse.auction` | open one listing by marketplace+id | 16191 | 10000 | 1.041 | 1.516 | 1.663 | 2.151 | 8.203 | 23.64 | 27.72 | 27.72 |
| `warehouse.auction` | review recent page | 16191 | 10000 | 1.165 | 1.651 | 1.831 | 2.560 | 8.465 | 16.17 | 23.65 | 23.65 |
| `warehouse.auction_analysis_input` | analysis input | 0 | 10000 | 0.553 | 0.716 | 0.812 | 1.159 | 2.460 | 11.22 | 11.77 | 11.77 |
| `warehouse.auction_behavior_observation` | behavior observations | 1 | 10000 | 0.543 | 0.651 | 0.705 | 0.883 | 2.242 | 7.984 | 8.660 | 8.660 |
| `warehouse.auction_collector` | my purchased marks LIMIT 500 | 33564 | 10000 | 1.579 | 2.544 | 2.666 | 2.936 | 9.439 | 19.62 | 25.85 | 25.85 |
| `warehouse.auction_comparable_review` | comparable review | 0 | 10000 | 0.542 | 0.702 | 0.795 | 1.104 | 2.745 | 7.831 | 12.57 | 12.57 |
| `warehouse.auction_component_observation` | component observations | 4 | 10000 | 0.555 | 0.676 | 0.740 | 0.953 | 2.136 | 7.176 | 14.38 | 14.38 |
| `warehouse.auction_condition_normalization` | condition normalization | 0 | 10000 | 0.531 | 0.665 | 0.749 | 1.084 | 2.306 | 12.19 | 12.33 | 12.33 |
| `warehouse.auction_detail` | open listing detail | 891 | 10000 | 0.908 | 1.512 | 1.679 | 2.302 | 8.857 | 11.84 | 14.80 | 14.80 |
| `warehouse.auction_event_context` | event context | 0 | 10000 | 0.529 | 0.663 | 0.736 | 0.995 | 2.387 | 3.930 | 12.45 | 12.45 |
| `warehouse.auction_pressing_assignment` | assignment for a listing | 3089 | 10000 | 0.668 | 1.458 | 1.635 | 2.256 | 8.684 | 12.41 | 12.55 | 12.55 |
| `warehouse.auction_price_snapshot` | price snapshot | 0 | 10000 | 0.516 | 0.627 | 0.677 | 0.823 | 1.629 | 3.538 | 3.590 | 3.590 |
| `warehouse.auction_purchase_review` | purchase review | 0 | 10000 | 0.504 | 0.606 | 0.662 | 0.911 | 1.479 | 2.788 | 3.864 | 3.864 |
| `warehouse.collection_bill` | bills for load-test account | 196 | 10000 | 0.564 | 0.699 | 0.780 | 1.048 | 2.520 | 7.870 | 13.14 | 13.14 |
| `warehouse.collection_bill_line` | bill lines for one bill | 374 | 10000 | 0.558 | 0.681 | 0.751 | 0.974 | 2.226 | 6.964 | 12.30 | 12.30 |
| `warehouse.gripsweat_sale` | open gripsweat archive row | 919 | 10000 | 1.076 | 1.561 | 1.704 | 2.326 | 8.529 | 9.791 | 21.76 | 21.76 |
| `warehouse.gripsweat_source` | list probe sources | 6 | 10000 | 1.146 | 1.590 | 1.736 | 2.446 | 8.816 | 10.84 | 15.46 | 15.46 |
| `warehouse.label` | label lookup | 280 | 10000 | 0.578 | 0.753 | 0.860 | 1.238 | 2.716 | 8.580 | 16.43 | 16.43 |
| `warehouse.listing_lineage` | listing lineage | 0 | 10000 | 0.486 | 0.588 | 0.656 | 0.992 | 1.354 | 2.814 | 3.912 | 3.912 |
| `warehouse.listing_lineage_member` | lineage members | 0 | 10000 | 0.485 | 0.598 | 0.683 | 1.071 | 1.397 | 2.176 | 2.183 | 2.183 |
| `warehouse.owned_copy` | shelf list for account | 1,286 during table reads | 10000 | 2.598 | 2.999 | 3.135 | 4.277 | 10.61 | 20.58 | 25.11 | 25.11 |
| `warehouse.pressing_component_expectation` | completeness expectations | 1 | 10000 | 0.532 | 0.639 | 0.694 | 0.884 | 1.700 | 2.468 | 2.999 | 2.999 |
| `warehouse.pressing_identity` | open pressing by id | 1123 | 10000 | 0.633 | 1.355 | 1.542 | 2.089 | 7.967 | 12.03 | 14.35 | 14.35 |
| `warehouse.pressing_matrix_runout` | matrix/runout | 0 | 10000 | 0.528 | 0.649 | 0.718 | 0.966 | 2.206 | 4.064 | 11.48 | 11.48 |
| `warehouse.release_family` | family lookup | 1040 | 10000 | 0.584 | 0.763 | 0.872 | 1.281 | 2.814 | 10.67 | 11.79 | 11.79 |

SQL stays in the low milliseconds. `warehouse.owned_copy` shelf list p50 **2.60 ms**. The collector page is slow because of Python enrichment and the single sync process, not because those SELECTs are unindexed.

## Warehouse randomized DML (throwaway `owned_copy` only)

8 workers, n=20000, 1806 ops/s. Each op randomly chosen: insert / update / delete / select. Operator owned count after: **68**.

| Op | n | p50 | p90 | p95 | p99 | p99.9 | p99.99 | p100 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| select | 5088 | 3.892 | 4.801 | 5.117 | 5.750 | 8.589 | 10.60 | 10.60 |
| insert | 4902 | 4.098 | 5.094 | 5.427 | 6.353 | 140.0 | 142.5 | 142.5 |
| update | 5022 | 4.504 | 5.563 | 5.917 | 6.758 | 9.482 | 141.2 | 141.2 |
| delete | 4988 | 4.389 | 5.405 | 5.736 | 6.709 | 8.683 | 144.0 | 144.0 |

Insert/update/delete p99.99 ~140 ms is a lock/checkpoint tail under 8 writers. Select p100 stayed at 10.6 ms.

## pgbench randomized transactions (isolated `auction_pgbench`)

Custom scripts, not TPC-B. Each transaction draws random ids. Isolated DB so warehouse tables were never written by pgbench.

| Workload | What it does | clients | duration | tx | fail | TPS |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| random insert | `INSERT … ON CONFLICT` into `load_scratch` with random id 1..1e9 | 8 | 20 s | 188,091 | 0 | 9,422 |
| random update | `UPDATE pgbench_accounts` at random aid | 8 | 20 s | 187,524 | 0 | 9,388 |
| random delete | `DELETE` random scratch id, then reseed | 8 | 20 s | 103,972 | 0 | 5,206 |
| random mix | BEGIN; random account update; random insert/upsert; maybe delete; COMMIT | 8 | 20 s | 55,940 | 0 | 2,801 |
| select-only | builtin PK lookup | 8 | 80 s | 1,108,591 | 0 | 13,862 |

Latency from `pgbench -l` logs, converted to ms, nearest-rank:

| Workload | n | p50 | p90 | p95 | p99 | p99.9 | p99.99 | p99.999 | p99.9999 | p100 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| random insert | 188091 | 0.817 | 1.016 | 1.104 | 1.445 | 2.718 | 10.05 | 26.90 | 26.92 | 26.92 |
| random update | 187524 | 0.816 | 1.018 | 1.109 | 1.547 | 3.332 | 10.22 | 31.27 | 31.28 | 31.28 |
| random delete | 103972 | 1.388 | 1.938 | 2.369 | 3.967 | 9.577 | 21.73 | 28.73 | 29.92 | 29.92 |
| random mix | 55940 | 2.761 | 3.246 | 3.492 | 4.515 | 10.65 | 30.49 | 39.51 | 39.51 | 39.51 |
| select-only 25s | 347758 | 0.528 | 0.702 | 0.799 | 1.272 | 3.563 | 11.59 | 30.09 | 30.23 | 30.23 |
| select-only 1.11M samples | 1108591 | 0.531 | 0.704 | 0.795 | 1.237 | 3.652 | 10.52 | 30.31 | 31.70 | 31.71 |

The 1,108,591-sample select run is the one large enough for p99.9999 to be a different nearest-rank sample from p100 (**31.698 ms** vs **31.712 ms**). Mix n=55,940 so p99.999 and p99.9999 equal p100.

Custom insert/update/delete/mix ran at scaling factor 1 (`aid` range 100,000) even though `auction_pgbench` was initialized at scale 10.

## Warehouse counts at measure time

| Marketplace | `warehouse.auction` |
| --- | ---: |
| yahoo_auction | 11,579 |
| ebay | 1,679 |
| yahoo_fleamarket | 1,048 |
| buyee | 1,012 |
| gripsweat | 735 |
| recordcity | 76 |
| log | 34 |
| facebook | 21 |
| discogs | 7 |
| **total** | **16,191** |

Older ingest wall-clock percentiles (Buyee WAF, Yahoo HTTPS) remain in [2026-11-19-performance-percentiles.md](2026-11-19-performance-percentiles.md).

## Reading

- Postgres can do ~14k random PK selects/s. The review UI cannot, because one sync uvicorn worker runs the page.
- A single collector sitting on shelf is ~150 ms after warmup. Eight concurrent collectors still see shelf p50 under 300 ms.
- Sixteen concurrent collectors already push multi-second tails. Twenty-four is the interactive break. Sixty-four saturates the process; health checks queue.
- Raising Postgres `max_connections` will not fix this. The process, the sync routes, and the default pool are the ceiling.
- Acquisition still `LIMIT 500`. Shelf SQL for 1,218 seed copies is 2.6 ms; `/api/collection/shelf` is not.

## Read / sweep / soak at collector concurrency

This machine has one collector, not a large VU farm. After the breakpoint ramps, the remaining tests used **1–8 VUs**. Same throwaway account, isolated HTTPS `:8511`, nearest-rank.

Each VU loops health, me, shelf, acquisition, spend, stats, review, facets, sales, match, library, artists, then sleeps 200 ms.

### Read (2 VUs, 45 s)

| Metric | Value |
| --- | --- |
| Requests | 528, 0 fail |
| Mixed p50 / p95 / p99 / p99.9 / p100 | 57.4 / 1,093 / 1,229 / 1,379 / 1,379 ms |
| Shelf p50 | 255 ms (still warming) |
| Match p50 | 1,107 ms |
| Health p50 | 1.8 ms |

n=528 so p99.9 equals p100.

### Sweep (20 s hold at each VU)

| VUs | n | mixed p50 | mixed p95 | mixed p99 | mixed p100 | shelf p50 | match p50 | health p50 | fail |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 156 | 53.5 | 780 | 833 | 1,048 | 165 | 781 | 1.8 | 0 |
| 2 | 264 | 54.9 | 1,016 | 1,240 | 1,321 | 144 | 1,068 | 1.9 | 0 |
| 4 | 360 | 84.5 | 1,654 | 2,130 | 2,518 | 197 | 1,768 | 1.4 | 0 |
| 8 | 408 | 133 | 2,750 | 6,580 | 7,188 | 294 | 2,845 | 3.5 | 0 |

One collector is comfortable. Two tabs already push match over 1 s. Eight concurrent loops push mixed p99 to 6.6 s.

### Soak (2 VUs, 8 min)

| Metric | Value |
| --- | --- |
| Requests | 7,212, 0 fail, 15.0 req/s |
| Mixed p50 / p95 / p99 / p99.9 / p100 | 55.8 / 818 / 905 / 1,254 / 1,463 ms |
| Shelf p50 / p99 / p100 | 150 / 221 / 257 ms |
| Match p50 / p99 / p100 | 825 / 1,274 / 1,463 ms |
| Isolated API RSS | 55 MB → ~230 MB in the first minute, then flat ~245 MB |
| Isolated API CPU | peak 58% |

Per-minute mixed p50 stayed 54–57 ms for all 8 minutes. No latency drift. Match queue SQL itself measured p50 **782 ms** (n=40) — the slow page is that query, not the 5 ms shelf SELECT.

## DB tune sweep

Warehouse is **295 MB**. Cache hit was already **98.87%**. Colima VM is **4 GiB**. Host has 16 GiB.

| Knob | Before | After |
| --- | --- | --- |
| `shared_buffers` | 128 MB | 256 MB (restart) |
| `work_mem` | 4 MB | 16 MB |
| `maintenance_work_mem` | 64 MB | 256 MB |
| `effective_cache_size` | 4 GB | 2 GB |
| `random_page_cost` | 4 | 1.1 |
| `effective_io_concurrency` | 1 | 200 |

`ANALYZE` ran first. Live `:8501` recovered to health 200 immediately after the Postgres restart.

### Warehouse read p50 (ms, n=4,000)

| Path | Baseline | After ANALYZE | After GUC reload | After shared_buffers 256 MB |
| --- | ---: | ---: | ---: | ---: |
| auction PK | 0.545 | 0.567 | 0.578 | 0.549 |
| auction page 50 | 0.653 | 0.660 | 0.647 | 0.631 |
| owned_copy shelf | 5.13 | 4.96 | 5.34 | 5.13 |
| collector LIMIT 500 | 1.70 | 1.72 | 1.95 | 1.78 |
| catalog ILIKE `%MR%` | 1.69 | 1.92 | 1.86 | **1.21** |

### pgbench select-only, 4 clients, 20 s

| Pass | TPS | p50 | p99 | p99.9 | p100 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Baseline | 7,494 | 0.502 | 0.988 | 2.61 | 17.7 |
| After GUC reload | 7,808 | 0.491 | 0.814 | 1.39 | 8.64 |
| After shared_buffers 256 MB | 7,658 | 0.489 | 0.977 | 2.36 | 22.6 |

### API read after tune (2 VUs, 30 s)

| Pass | mixed p50 | shelf p50 | match p50 | fail |
| --- | ---: | ---: | ---: | ---: |
| After GUC reload | 57.5 | 148 | 1,028 | 0 |
| After shared_buffers 256 MB | 54.1 | 140 | 1,032 | 0 |

**Bump:** catalog ILIKE SQL p50 1.69 → 1.21 ms. pgbench tail improved after the SSD planner GUCs. Collector page latency did not move in any useful way: soak shelf p50 stayed ~150 ms, match stayed ~0.8–1.0 s. Tuning Postgres further will not lift the UI. The next bump is the match-queue query and the single sync Python process.

## Why match queue was the latency bottleneck

Measured on the live warehouse after the breakpoint / soak / tune work. Same nearest-rank rule. These timings are SQL/Python function calls, not a new k6 ramp.

`GET /api/match/queue` was the slow page in every load pass: 1 VU match p50 **786 ms**, soak match p50 **825 ms**, 2 VU read match p50 **1,107 ms**. Shelf SQL was **2.6 ms**. The match page was slow because of one view.

### The view computed display fields by rebuilding every auction as JSON

`system.new_auction_assignment_queue` did this for every `warehouse.auction` row:

1. `to_jsonb(auction_record.*)` — full row to JSON, ~1.9 KB average, ~30 MB across 16,191 auctions.
2. Read `title`, `catalog_number`, `auction_url`, and a timestamp back out of that JSON with `->>`.
3. Fall through JSON keys that are **not columns** on `warehouse.auction`: `auction_title`, `listing_title`, `item_title`, `catalog`, `catalog_hint`, `url`, `listing_url`, `source_url`, `updated_at`, `ingested_at`, `fetched_at`.
4. Store `source_changed_at` as **text**, then `ORDER BY source_changed_at DESC`.

`warehouse.auction` already has `title`, `catalog_number`, `auction_url`, and `created_at`. It has no `updated_at` / `ingested_at` / `fetched_at`, so `source_changed_at` was always the JSON text of `created_at`. On 13,102 unassigned rows that text matched `to_jsonb(created_at)` on every row.

Postgres cannot push `LIMIT 200` through that work. The list plan seq-scanned / anti-joined unassigned auctions, built JSON for each surviving row, sorted the whole set, then applied account visibility, then kept 200. Hash anti-join + JSON extract took ~698 ms of a **715 ms** list. Dropping `auction_payload` from the SELECT still left **629 ms**, because title/sort still came from JSON. Count and marketplace queries stayed **8–13 ms**: they only need `marketplace` and `listing_id`, so the planner skipped JSON.

Search was worse. `ILIKE '%…%'` on the JSON-derived title/catalog seq-scanned all 16,191 auctions, built JSON per row, and took **935 ms** p50 to return 43 hits.

The API made three round trips: list, count, marketplaces. Typical SQL sum was **726 ms**, almost all list.

### Why this hurt more than other tables

Every-table reads stayed in the low milliseconds (`warehouse.auction` PK p50 **1.04 ms**, `owned_copy` shelf list p50 **2.60 ms**). Completeness views are window queries over 7,468 snapshots, not JSON rebuilds. The JSON view was the only interactive SQL path in the hundreds of milliseconds. Under the single sync uvicorn worker, that 0.7–1.1 s query also queued other collectors: 2 VUs already pushed match over 1 s.

### What changed

Revision `f4a8c2d1e907` rewrites the queue view to project `title`, `catalog_number`, `auction_url`, and `created_at` from `warehouse.auction`. `auction_payload` is still `to_jsonb(auction_record)` for Streamlit / detail, but display and sort no longer extract those fields from a JSON copy of the row.

Python list/search now filters `warehouse.auction` on the real columns, `ORDER BY created_at`, `LIMIT`, then builds JSON only for the page. Detail uses a point lookup (`get_unassigned_auction`) instead of re-running search. Nav match summary calls `queue_count` instead of `WHERE account_id` on a view that has no `account_id` (that error was swallowed and the badge was always 0).

After the rewrite, repeated list SQL still climbed from ~25 ms toward ~70 ms once psycopg auto-prepared the statement. The optional `:marketplace = ''` / `:search = ''` filters made that prepared generic plan slower than a custom plan. Collector Review now opens Postgres with `prepare_threshold=None`, so each execution keeps a custom plan.

Top 200 rewritten rows matched the old view on keys, title, catalog hint, URL, `source_changed_at`, fingerprint, and payload. Search `12345` still returns the same 43 listings.

### Before / after percentiles (ms)

Measured 2026-12-19 on the live warehouse with throwaway `loadtest@example.invalid`. Same nearest-rank rule. **No interpolation.** p100 = max. These are SQL timings, one client, after 20 warmups. Before SQL inlines the original JSON view. After SQL is the rewritten `warehouse.auction` path with prepared statements disabled.

When `ceil(p/100 × n) = n`, that percentile is the same sample as p100. Before list/search/detail used n=2,000, so p99.99 and above collapse to p100. Before three used n=400, so p99.9 and above collapse to p100. After list/search/count used n=100,000, so p99.999 is distinct and p99.9999 equals p100. After detail used n=1,000,000, so p99.9999 is distinct from p100.

Percentage reduction = `(before − after) / before × 100`. A reduction is shown only when that percentile is a distinct nearest-rank sample on **both** sides. Count SQL was already a key-only anti-join; it was not the JSON bottleneck.

#### List `LIMIT 200`

| Percentile | Before n=2,000 | After n=100,000 | Reduction |
| --- | ---: | ---: | ---: |
| p50 | 692.7 | 27.7 | **96.0%** |
| p90 | 700.0 | 29.5 | **95.8%** |
| p95 | 703.1 | 30.4 | **95.7%** |
| p99 | 708.6 | 35.3 | **95.0%** |
| p99.9 | 912.6 | 58.3 | **93.6%** |
| p99.99 | 1,072.0 (= p100) | 103.7 | n too small on before |
| p99.999 | 1,072.0 (= p100) | 148.3 | n too small on before |
| p99.9999 | 1,072.0 (= p100) | 232.9 (= p100) | n too small on both |
| p100 | 1,072.0 | 232.9 | 78.3% |

#### Search `12345`

| Percentile | Before n=2,000 | After n=100,000 | Reduction |
| --- | ---: | ---: | ---: |
| p50 | 906.4 | 32.7 | **96.4%** |
| p90 | 916.8 | 34.2 | **96.3%** |
| p95 | 919.9 | 34.9 | **96.2%** |
| p99 | 925.6 | 38.2 | **95.9%** |
| p99.9 | 930.3 | 53.2 | **94.3%** |
| p99.99 | 933.3 (= p100) | 87.9 | n too small on before |
| p99.999 | 933.3 (= p100) | 122.7 | n too small on before |
| p99.9999 | 933.3 (= p100) | 225.0 (= p100) | n too small on both |
| p100 | 933.3 | 225.0 | 75.9% |

#### List + count + marketplaces

| Percentile | Before n=400 | After n=50,000 | Reduction |
| --- | ---: | ---: | ---: |
| p50 | 710.9 | 42.3 | **94.1%** |
| p90 | 717.9 | 45.1 | **93.7%** |
| p95 | 721.3 | 46.0 | **93.6%** |
| p99 | 729.2 | 47.7 | **93.5%** |
| p99.9 | 748.1 (= p100) | 54.0 | n too small on before |
| p99.99 | 748.1 (= p100) | 148.4 | n too small on before |
| p99.999 | 748.1 (= p100) | 720.2 (= p100) | n too small on both |
| p99.9999 | 748.1 (= p100) | 720.2 (= p100) | n too small on both |
| p100 | 748.1 | 720.2 | not comparable: before n=400 never sampled a 720 ms spike |

#### Count

| Percentile | Before n=100,000 | After n=100,000 | Reduction |
| --- | ---: | ---: | ---: |
| p50 | 7.68 | 7.68 | 0.0% |
| p90 | 7.89 | 7.88 | 0.1% |
| p95 | 8.10 | 8.10 | 0.1% |
| p99 | 8.64 | 8.61 | 0.3% |
| p99.9 | 9.35 | 9.23 | 1.3% |
| p99.99 | 14.58 | 14.87 | −2.0% |
| p99.999 | 19.14 | 16.95 | 11.4% |
| p99.9999 | 27.22 (= p100) | 18.25 (= p100) | n too small |
| p100 | 27.22 | 18.25 | 32.9% |

Count stayed in the same 8 ms band. The rewrite did not target this query.

#### Detail by marketplace + listing id

Before detail reused search. After detail is a point lookup.

| Percentile | Before n=2,000 | After n=1,000,000 | Reduction |
| --- | ---: | ---: | ---: |
| p50 | 100.6 | 0.606 | **99.4%** |
| p90 | 102.6 | 0.750 | **99.3%** |
| p95 | 104.0 | 0.774 | **99.3%** |
| p99 | 106.0 | 0.863 | **99.2%** |
| p99.9 | 108.3 | 1.11 | **99.0%** |
| p99.99 | 112.2 (= p100) | 5.79 | n too small on before |
| p99.999 | 112.2 (= p100) | 11.67 | n too small on before |
| p99.9999 | 112.2 (= p100) | 15.46 | n too small on before |
| p100 | 112.2 | 16.57 | 85.2% |

After detail n=1,000,000 is the match path large enough for p99.9999 to be a different sample from p100 (**15.46 ms** vs **16.57 ms**).

SQLAlchemy `list_unassigned_auctions` on the Collector Review engine, n=80 after warmup: p50 **27.7 ms**, p90 **30.9 ms**, p95 **31.7 ms**, p99 **33.3 ms**, p100 **33.3 ms**.

Count / marketplace queries were already cheap. Other warehouse tables were already cheap. Completeness alerts (~64 ms p50) are the next SQL cost on the Match page, still above the rewritten list p50 and far below the old JSON list. Shelf page latency remains Python enrichment on the sync process, not the 2.6 ms shelf SELECT.

The earlier k6 / soak match page times (1 VU p50 786 ms, soak p50 825 ms) were measured **before** this rewrite.

## 20 Dec 2026 v2 remeasure (Hypercorn h2c)

Isolated v2 HTTPS `:8512` → Hypercorn h2c `:8513`. Throwaway `loadtest@example.invalid` only. Live `:8501` was not load-tested. Nearest-rank, no interpolation, p100 = max. Isolated stacks were stopped afterwards. Operator owned copies stayed 68.

v1 isolated comparison was Caddy `:8514` → uvicorn HTTP/1.1 `:8515`. Live pcap still shows TLS ALPN h2 on `:8501` and `PRI * HTTP/2.0` on `:8503`.

Default Hypercorn `keep_alive_max_requests=1000` sent GOAWAY at LastStreamID 2001. Caddy turned in-flight streams into 502. Isolated v2 was restarted with `keep_alive_max_requests=1000000` and `h2_max_concurrent_streams=256`. After that, 1,200 HTTP/2 health GETs and the k6 runs below had 0 fails. Live `:8503` later picked up the same keep-alive change.

| Run | n | mixed p50 | mixed p99 | mixed p99.9 | mixed p99.99 | mixed p99.999 | mixed p99.9999 | mixed p100 | fail |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| v2 read 2 VU 45 s | 1,464 | 39.3 | 130.2 | 155.0 | 159.1 | 159.1 | 159.1 | 159.1 | 0 |
| v1 read 2 VU 45 s | 1,488 | 38.0 | 129.7 | 137.5 | 138.0 | 138.0 | 138.0 | 138.0 | 0 |
| v2 sweep 8 VU 20 s | 1,992 | 45.6 | 229.1 | 321.1 | 341.8 | 341.8 | 341.8 | 341.8 | 0 |
| v2 soak 2 VU 8 min | 15,696 | 39.2 | 129.4 | 149.8 | 184.5 | 190.1 | 190.1 | 190.1 | 0 |

Soak match p50 is **76.6 ms**, down from **825 ms** before the queue rewrite. 48 `/api/auth/me` GETs on isolated v2: HTTP/2 median **43.1 ms**, forced HTTP/1.1 median **49.3 ms**. Review 100-listing JSON stayed ~217 ms either way.

pgbench select-only 1,042,146 samples: p50 0.632 ms, p99.9999 15.543 ms, p100 17.238 ms, 0 fail.

## 20 Dec 2026 evening: pcap, every-table pgbench, k6

Live pcap after restart: `live-after-restart-lo0.pcap` sha256 `4b24267cd168fc3f8b30352bee1154c65a51a225f43bd0797f9501686dcdf879`. Browser hop TLS 1.3 HTTP/2. Caddy forwarded Review GETs to Hypercorn on one h2c TCP connection, stream ids 1..25. HTTP/1.1 on 8503 during that fan-out: 0.

pgbench swept every application table plus the isolated pgbench tables at clients 8, 16, 32, 64, 128, 256. Each transaction drew a new random row. 434 runs, 0 fails. `max_connections` was 320 during the sweep and restored to 100 afterwards.

| Workload | n | p50 | p99 | p99.9 | p99.99 | p99.999 | p99.9999 | p100 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| pgbench_accounts 90 s, 8 clients | 1,232,046 | 0.553 | 1.103 | 2.517 | 6.762 | 38.943 | 52.083 | 52.277 |
| warehouse.auction 60 s, 8 clients | 362,014 | 1.222 | 2.906 | 4.740 | 17.225 | 112.629 | 114.054 | 114.054 |
| raw.page SELECT * , 8 clients | 1,642 | 15.715 | 76.218 | 101.137 | 105.967 | 105.967 | 105.967 | 105.967 |
| raw.page metadata, 8 clients | 52,728 | 0.705 | 1.539 | 2.954 | 7.355 | 10.866 | 10.866 | 10.866 |

`warehouse.auction_collector` OFFSET scans were replaced with a dense key lookup for the bench. `raw.page` SELECT * is html payload, about 269 KB per row.

k6 isolated 8512, throwaway account, 68 copies, 0 fail:

| Run | n | mixed p50 | mixed p99 | mixed p99.9 | mixed p99.99 | mixed p99.999 | mixed p99.9999 | mixed p100 | fail |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| read 2 VU 45 s | 1,416 | 30.0 | 147.5 | 158.6 | 158.8 | 158.8 | 158.8 | 158.8 | 0 |
| sweep 8 VU 20 s | 1,920 | 39.3 | 262.2 | 333.2 | 342.2 | 342.2 | 342.2 | 342.2 | 0 |
| soak 2 VU 8 min | 14,832 | 30.6 | 151.3 | 209.1 | 298.7 | 299.9 | 299.9 | 299.9 | 0 |

Live `:8503` was restarted after a host stall and now has the keep-alive change.

## 20 Dec 2026 night: live keep-alive and Hypercorn workers

Live `:8501` keep-alive probe, health only. 1,200 HTTP/2 health GETs. pcap `live-keepalive-1200-lo0.pcap` sha256 `8e41da0d634c76052ad2490197aeac88e974fc3898cfa289ec624568ff27eb21`. Caddy opened one TCP connection to Hypercorn `:8503`. Backend stream ids 1..2399. HTTP/1.1 on 8503: 0. GOAWAY: 0. 502: 0. QUIC: 0.

Isolated k6 on `:8512`, throwaway `loadtest@example.invalid`, 68 copies, nearest-rank, 0 fail. Live `:8501` was not load-tested.

| Run | n | mixed p50 | mixed p99 | mixed p99.9 | mixed p99.99 | mixed p99.999 | mixed p99.9999 | mixed p100 | fail |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 worker, read 2 VU 45 s | 1,440 | 32.2 | 146.9 | 382.3 | 382.6 | 382.6 | 382.6 | 382.6 | 0 |
| 2 workers, read 2 VU 45 s | 1,440 | 31.8 | 154.0 | 276.5 | 281.2 | 281.2 | 281.2 | 281.2 | 0 |
| 1 worker, sweep 8 VU 20 s | 1,728 | 50.0 | 321.9 | 432.1 | 450.0 | 450.0 | 450.0 | 450.0 | 0 |
| 2 workers, sweep 8 VU 20 s | 1,716 | 47.9 | 336.0 | 528.7 | 572.1 | 572.1 | 572.1 | 572.1 | 0 |

Two workers did not beat one worker at 8 VUs on this Mac. Live stays at `AUCTION_API_WORKERS=1`. Isolated `:8511`–`:8515` were stopped afterwards. Throwaway rows were cleaned. Operator owned copies stayed 68. Isolated Docker Review `:8521` stayed up.

## 20 Dec 2026 night: MetalLB and HTTP/3

MetalLB is a bare-metal Kubernetes LoadBalancer. This Mac has no running k3d or kind cluster, kubectl has no current context, and Collector Review is loopback Caddy. MetalLB is not needed until a LAN Kubernetes LoadBalancer must own a real IP.

HTTP/3 was first proven on isolated host Caddy `:8512` → Hypercorn `:8513`. Live `:8501` then enabled `protocols h1 h2 h3`. Docker Review `:8521` stays HTTP/2 because Colima `portForwarder: ssh` does not carry published UDP to the Mac. Isolated `:8512`/`:8513` were stopped afterwards. k8s and MetalLB are not required for custom SNI: Caddy already selects the mkcert cert from the TLS hostname. The current cert names are `localhost`, `127.0.0.1`, and `::1`.

Tuned GUCs were applied with `ALTER SYSTEM` on `auction-etl-db-1` and survive container restart via `postgresql.auto.conf`. `compose.auction-etl.yml` now passes the same values on the Postgres command line so a recreated container keeps them.

## 20 Dec 2026 night: final HTTP/2 and QUIC pcap

Capture design followed the record-platform and Off-Campus Housing Tracker QUIC labs: Homebrew curl with ngtcp2, `--http3-only` so there is no HTTP/2 fallback, hostname `localhost` with SNI, dumpcap on `lo0`, drain 5 seconds, tshark QUIC packet types, and `SSLKEYLOGFILE` decrypt. Those labs treat 0-RTT as optional. The strict gate is Initial, Handshake, 1-RTT, QUIC version 1, ALPN `h3`, and decrypted HTTP/3.

Live `:8501` was not load-tested. Health GETs only. Operator owned copies stayed 68. Isolated Docker Review `:8521` stayed HTTP/2 200.

| Capture | sha256 | Wire result |
| --- | --- | --- |
| Forced HTTP/2 `live-h2-keyed-lo0.pcap` | `72ccb58eeeea88b55843c0a0ca9dc2c8a0c315fd5e4455da352b2f5282ac1456` | TCP 8501: 33. UDP 8501: 0. QUIC: 0. ALPN `h2`. Decrypted `GET /api/health`. Caddy → Hypercorn HTTP/2 on 8503. |
| Cold HTTP/3 `live-h3-cold-keyed-lo0.pcap` | `c1d719e408ab60d692347c6d791e34ece99d6da3eb6ea923d58d94f2d04517b5` | UDP 8501: 17. TCP 8501: 0. QUIC version `0x00000001`. Version negotiation: 0. Initial + Handshake + 13 short-header 1-RTT. TLS 1.3, cipher `TLS_AES_128_GCM_SHA256`, ALPN `h3`, SNI `localhost`. Decrypted HTTP/3 `GET /api/health` → 200. Backend hop stayed HTTP/2 on 8503. |
| Five HTTP/3 GETs `live-h3-repeat-lo0.pcap` | `18b52bf2c5f02f5dcf0c779a446e67f4f33ae5102f6b96557dedcee0c128e13b` | 5× HTTP/3 200. QUIC packets: 81. TCP 8501: 0. Five decrypted HTTP/3 GETs. Initial frames: 25. Handshake frames: 15. 1-RTT short headers: 61. |
| 0-RTT attempt `live-h3-0rtt-retry-lo0.pcap` | `e94870486b9270080cdc65f2ffb6ea7d8c43f58933adc79f3f9a3867c9713a15` | Second curl process still did a full Initial handshake. `quic.long.packet_type==1` (0-RTT): 0. This curl build lists `--ssl-sessions` but libcurl rejects it, so tickets did not persist across processes. 0-RTT is not required to prove QUIC. |

HTTP/3 on live `:8501` is QUIC v1 with a real handshake, not a UDP fluke. HTTP/3 stops at Caddy. Hypercorn stays h2c.

## 20 Dec 2026 night: 0-RTT and full Collector Review walk

Homebrew curl 8.19 still cannot persist HTTP/3 tickets (`--ssl-sessions` is rejected by this libcurl). 0-RTT needs a client that keeps a TLS session cache and opens a new QUIC connection. A local quic-go HTTP/3 client did that against live Caddy. GET only. Throwaway `loadtest@example.invalid`. Live `:8501` was not load-tested.

| Capture | sha256 | Result |
| --- | --- | --- |
| Go 0-RTT health `h3-0rtt-go-lo0.pcap` | `f4ef3e92125d5acde07fa7d1cc8bcc52bf87816bd491223f11888c80e5c907dc` | First GET HTTP/3 200, `did_resume=false`, 39.6 ms. Second new connection HTTP/3 200, `did_resume=true`, 10.5 ms. Frame 37: `quic.long.packet_type` `0,1` (Initial + 0-RTT) to UDP 8501. TCP 8501: 0. |
| Go 0-RTT `/api/auth/me` `h3-0rtt-me-lo0.pcap` | `625ef5158cbc2db37d53ab8c028a6de187d51425358bce50459c8c7a9e799c55` | Throwaway session. First 200 / 27.5 ms / resume false. Second 200 / 6.0 ms / resume true. One 0-RTT packet to UDP 8501. |
| Full walk `full-h2-h3-walk-lo0.pcap` | `c8f2910282ba5e84f2bd6ad5fd170d4712eb5eba9f1a42f1bf69390f6dc1e392` | 58 GETs: SPA shells, JS/CSS, health, nav, and authenticated collector APIs. HTTP/2 29/29 and HTTP/3 29/29. Unauthenticated `/api/auth/me` stayed 401. Decrypted HTTP/3 paths matched the walk. Backend hop stayed HTTP/2 on 8503. |
| HTTP/3 multiplex `h3-mux-lo0.pcap` | `850cf91c1db6ea249533dca6b5d7028b926d488f9df6033cd09af578d5d72aa5` | One curl `--http3-only --parallel` batch. TCP 8501: 0. QUIC streams 0,4,8,12,16,20,24,28 carried health, me, shelf, review listings, match queue, artists, CSS, and `/home`. |

Single-sample walk times are not percentiles. First HTTP/2 `/api/collection/shelf` was 5.839 s; the later HTTP/3 shelf GET was 0.079 s. That first-hit cost is process warmup, not a protocol ranking.

Throwaway rows were cleaned afterwards. Operator owned copies stayed 68.

## 20 Dec 2026 night: HTTP/1.1, HTTP/2, and HTTP/3 on loopback

The three application edge protocols are HTTP/1.1, HTTP/2, and HTTP/3. Live proof stayed on host Caddy `127.0.0.1:8501` with SNI `localhost`. The cheap path is that loopback bind: TCP 8501 for HTTP/1.1 and HTTP/2, UDP 8501 for HTTP/3. No Kubernetes, NodePort, MetalLB, or socat hop.

Forced clients: Homebrew curl `--http1.1`, `--http2`, and `--http3-only`. Live `:8501` was not load-tested. Throwaway `loadtest@example.invalid`. Operator owned copies stayed 68. Isolated Docker Review `:8521` stayed HTTP/2 200.

| Capture | sha256 | Wire result |
| --- | --- | --- |
| Health trio `live-h1h2h3-health-lo0.pcap` | `1be1f6744f9de39a2b10c4e3b0f21c32d2f2335f9865b0934abd4691df06e01c` | Three `/api/health` GETs. HTTP/1.1: TCP 8501, ALPN `http/1.1`, decrypted `GET /api/health` → 200. HTTP/2: TCP 8501, ALPN `h2`. HTTP/3: UDP 8501, QUIC v1, ALPN `h3`. NodePort 30443: 0. Backend hop HTTP/2 on 8503. HTTP/1.1 on 8503: 0. |
| Full walk `full-h1h2h3-walk-lo0.pcap` | `d443387ec4de2ff2393e4df86eb9482fa5fde1899783a02757a5f4096ccfb41c` | 87 GETs: SPA shells, JS/CSS, health, nav, and authenticated collector APIs. HTTP/1.1 29/29, HTTP/2 29/29, HTTP/3 29/29. Each protocol: 28×200 and unauthenticated `/api/auth/me` 401. SNI `localhost` on all 87 handshakes. TLS 1.3. Decrypted HTTP/1.1, HTTP/2, and HTTP/3 paths matched the walk. Caddy → Hypercorn carried 87 HTTP/2 GETs on 8503. HTTP/1.1 on 8503: 0. QUIC v1 Initial + Handshake on the HTTP/3 third. NodePort: 0. |

Single-sample walk times are not percentiles. HTTP/1.1 stays available for clients that do not speak HTTP/2 or HTTP/3. Caddy still upgrades the Hypercorn hop to h2c.

Throwaway rows were cleaned after this walk. Operator owned copies stayed 68.

## 21 Dec 2026: product-wide transport benchmark

The latest sequential transport artifact is [`transport-benchmark.md`](transport-benchmark.md). Live `:8501` ran 55 product GETs on HTTP/1.1, HTTP/2, and HTTP/3: 3,465 measured samples, 0 fails, throwaway `loadtest@example.invalid`. Mixed HTTP/2 p50 **13.670 ms**, p99 **207.801 ms**. Product walk pcap `live-h1h2h3-product-walk-lo0.pcap` sha256 `e05eb3410e89f5755dd71bf0dcc1df5bbe22a0bf9ec0ad33020d2b6589abbba5`, 165/165. k6 VU ramps stay documented above.

