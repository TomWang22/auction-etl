# Collector Review transport benchmark (product-wide)

Generated: `2026-12-21`
Live sequential run: `2026-12-21T09:55:24.613900+00:00` → `2026-12-21T09:58:54.938782+00:00`
Account under test: throwaway `loadtest@example.invalid` (`ab787df9-8089-5b2e-8454-989c56a46a87`).
Operator collection stayed at 68 owned copies. Live door: host Caddy `https://localhost:8501`. Isolated `:8511` stayed down.

Nearest-rank percentiles. **No interpolation.** Rank = `ceil(p/100 * n)`. **p100 = max observed**. When `n = 21`, p99.9 collapses to p100. Compact numbers also live in [`transport-benchmark.json`](transport-benchmark.json). Replay: `uv run python scripts/run_transport_benchmark.py`.

This is the latest product-wide transport artifact. The 20 Dec 2026 walks in [`warehouse-load-percentiles.md`](warehouse-load-percentiles.md) proved HTTP/1.1, HTTP/2, and HTTP/3 on the wire. Their single-sample times were not percentiles. This run measures every Collector Review product surface.

k6 VU ramps stay on isolated ports. This sequential GET bench used the live `:8501` door with the throwaway session cookie only. The operator identity was not used.

## What was measured

| Piece | Value |
| --- | --- |
| Client | Homebrew curl 8.19.0 with nghttp2 and ngtcp2 |
| Forced protocols | `--http1.1`, `--http2`, `--http3-only` |
| Host | SNI `localhost`, `--resolve localhost:8501:127.0.0.1` |
| Surfaces | 20 SPA shells, 2 assets, 3 unauthenticated APIs, 30 authenticated APIs = **55 GETs** per protocol |
| Warmup | 2 discarded samples per route per protocol |
| Measured samples | **21** per route per protocol |
| Live sample count | **3,465** (`55 × 3 × 21`) |
| Browser-like mux | 11 repeats of 9 parallel GETs per protocol |
| SPA served | `index-DMHqdPhw.js` (1,507,175 bytes), `index-C6LLpQYa.css` (24,933 bytes) |
| Review listing | `yahoo_fleamarket` / `1183413042` |
| Docker spare door | `https://localhost:8521` HTTP/2 only, same 55 routes |

Unauthenticated `/api/auth/me` expects 401. The signed-in `/api/auth/me` expects 200. Every other route expects 200. Observed HTTP versions were exactly `1.1`, `2`, and `3`.

## Live `:8501` result

**3,465 / 3,465** samples matched the expected status and protocol. Fails: **0**.

| Protocol | n | min | p50 | p90 | p95 | p99 | p99.9 | p100 | mean |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| HTTP/1.1 | 1155 | 6.183 | 13.921 | 107.913 | 137.458 | 204.751 | 226.033 | 228.557 | 36.381 |
| HTTP/2 | 1155 | 6.322 | 13.670 | 106.241 | 138.576 | 207.801 | 228.649 | 233.746 | 36.972 |
| HTTP/3 | 1155 | 7.245 | 15.024 | 109.068 | 138.650 | 210.863 | 220.764 | 222.837 | 38.109 |

Times are milliseconds. Mixed rows pool every product surface, so SPA shells pull p50 down and the heavy APIs set the tail. On loopback the three protocols stay close. Python page work dominates the slow routes.

### Browser-like mux wall time (ms)

Nine URLs in one curl `--parallel` batch: health, nav, me, `/home`, CSS, shelf, review listings, match queue, artists. Fails: **0** on all three protocols. `n = 11`, so p99, p99.9, and p100 are the same sample.

| Protocol | min | p50 | p90 | p95 | p100 | mean |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| HTTP/1.1 | 126.006 | 133.182 | 143.811 | 169.890 | 169.890 | 136.859 |
| HTTP/2 | 117.424 | 139.001 | 146.349 | 152.797 | 152.797 | 137.870 |
| HTTP/3 | 125.834 | 136.253 | 154.405 | 157.569 | 157.569 | 140.126 |

### Slowest live HTTP/2 surfaces (p50 ms)

SPA shells stayed under **11.484 ms** p50 on HTTP/2. `/api/health` p50 was **8.211 ms**. The 1.5 MB JS bundle p50 was **15.636 ms**. The tail is API payload and Python work:

| Path | Live HTTP/2 p50 | Docker `:8521` HTTP/2 p50 | Bytes |
| --- | ---: | ---: | ---: |
| `/api/library/normalize/queue` | 208.720 | 201.048 | 347,611 |
| `/api/match/alerts` | 163.865 | 152.495 | 1,220,308 |
| `/api/library/readiness` | 138.169 | 130.437 | 199,731 |
| `/api/review/listings?limit=50&tab=recent` | 121.969 | 100.707 | 70,012 |
| `/api/analytics/pressings` | 110.552 | 106.790 | 1,124 |
| `/api/review/listings/yahoo_fleamarket/1183413042/insights` | 107.440 | 107.513 | 5,646 |
| `/api/review/facets` | 82.956 | 81.421 | 273 |
| `/api/match/queue` | 71.111 | 59.868 | 85,372 |
| `/api/refresh/activity` | 65.180 | 50.801 | 1,704 |
| `/api/collection/shelf` | 62.432 | 34.663 | 77,602 |
| `/api/review/listings/yahoo_fleamarket/1183413042` | 58.517 | 38.231 | 3,530 |
| `/api/library/completeness/listings` | 58.461 | 46.017 | 93,213 |

`/api/library/normalize/queue` is the slowest live product GET. `/api/match/alerts` is the largest payload.

## Per-route live percentiles (ms)

| Path | Expect | Bytes | HTTP/1.1 p50 | HTTP/1.1 p99 | HTTP/2 p50 | HTTP/2 p99 | HTTP/3 p50 | HTTP/3 p99 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `/` | 200 | 396 | 10.173 | 17.317 | 9.273 | 13.892 | 10.747 | 14.517 |
| `/home` | 200 | 396 | 7.324 | 9.212 | 7.484 | 9.795 | 8.227 | 9.608 |
| `/collection` | 200 | 396 | 9.956 | 13.198 | 9.887 | 14.267 | 12.145 | 16.600 |
| `/refresh` | 200 | 396 | 10.689 | 13.874 | 11.349 | 13.406 | 12.306 | 18.625 |
| `/artists` | 200 | 396 | 10.399 | 21.730 | 11.484 | 14.786 | 11.780 | 15.399 |
| `/match` | 200 | 396 | 10.201 | 13.551 | 10.765 | 12.642 | 12.799 | 17.516 |
| `/completeness` | 200 | 396 | 9.936 | 13.647 | 10.056 | 14.565 | 11.714 | 15.024 |
| `/sales-by-pressing` | 200 | 396 | 8.940 | 11.916 | 8.792 | 11.275 | 8.682 | 13.195 |
| `/data-quality` | 200 | 396 | 9.308 | 12.298 | 9.103 | 14.723 | 9.978 | 14.023 |
| `/completeness-history` | 200 | 396 | 9.078 | 17.175 | 10.197 | 12.257 | 10.860 | 19.152 |
| `/refresh-history` | 200 | 396 | 10.057 | 15.798 | 9.803 | 11.919 | 10.022 | 12.742 |
| `/pressings` | 200 | 396 | 9.426 | 11.093 | 9.627 | 15.206 | 10.380 | 14.412 |
| `/pressing-contents` | 200 | 396 | 9.073 | 13.964 | 9.589 | 14.247 | 10.967 | 15.795 |
| `/evidence` | 200 | 396 | 8.162 | 12.984 | 8.892 | 15.912 | 9.595 | 11.488 |
| `/evidence-bulk` | 200 | 396 | 9.220 | 17.575 | 9.747 | 14.474 | 10.123 | 13.568 |
| `/guided-workflow` | 200 | 396 | 9.572 | 12.412 | 9.163 | 11.881 | 9.685 | 25.015 |
| `/normalize` | 200 | 396 | 10.149 | 13.871 | 9.594 | 12.714 | 11.199 | 15.754 |
| `/scoring-rules` | 200 | 396 | 9.400 | 13.882 | 10.415 | 14.459 | 10.931 | 17.881 |
| `/media-rules` | 200 | 396 | 9.685 | 12.355 | 10.213 | 14.063 | 10.161 | 24.889 |
| `/record-maintenance` | 200 | 396 | 8.998 | 14.027 | 9.158 | 14.579 | 9.815 | 15.880 |
| `/assets/index-DMHqdPhw.js` | 200 | 1,507,175 | 15.039 | 16.266 | 15.636 | 17.303 | 16.840 | 18.605 |
| `/assets/index-C6LLpQYa.css` | 200 | 24,933 | 9.015 | 30.825 | 9.797 | 13.543 | 12.027 | 17.657 |
| `/api/health` | 200 | 47 | 8.051 | 19.661 | 8.211 | 13.598 | 9.251 | 12.341 |
| `/api/nav` | 200 | 3,637 | 8.967 | 10.623 | 9.030 | 12.339 | 10.015 | 13.044 |
| `/api/auth/me` unauth | 401 | 37 | 8.713 | 11.881 | 7.974 | 12.384 | 9.297 | 12.490 |
| `/api/auth/me` session | 200 | 203 | 7.446 | 10.738 | 7.600 | 9.087 | 8.424 | 12.952 |
| `/api/collection/shelf` | 200 | 77,602 | 62.342 | 71.038 | 62.432 | 87.238 | 63.741 | 72.717 |
| `/api/collection/acquisition` | 200 | 87,802 | 40.526 | 48.225 | 44.526 | 55.509 | 43.261 | 59.963 |
| `/api/collection/spend?grain=month` | 200 | 21,779 | 31.229 | 45.453 | 29.718 | 70.037 | 32.934 | 43.709 |
| `/api/collection/stats?grain=year` | 200 | 402 | 47.606 | 63.329 | 48.771 | 59.458 | 48.691 | 68.703 |
| `/api/review/listings?limit=50&tab=recent` | 200 | 70,012 | 121.301 | 149.474 | 121.969 | 148.053 | 122.693 | 152.447 |
| `/api/review/facets` | 200 | 273 | 79.838 | 135.441 | 82.956 | 101.591 | 81.723 | 92.379 |
| `/api/review/listings/yahoo_fleamarket/1183413042` | 200 | 3,530 | 57.412 | 118.871 | 58.517 | 75.431 | 62.395 | 90.008 |
| `/api/review/listings/yahoo_fleamarket/1183413042/insights` | 200 | 5,646 | 107.913 | 186.733 | 107.440 | 178.920 | 112.369 | 133.539 |
| `/api/analytics/pressings` | 200 | 1,124 | 111.475 | 120.240 | 110.552 | 172.996 | 113.208 | 169.259 |
| `/api/analytics/pressings/sales?catalog_number=MR%203037&limit=20` | 200 | 20,491 | 58.162 | 66.451 | 58.044 | 65.564 | 58.640 | 63.637 |
| `/api/match/queue` | 200 | 85,372 | 70.317 | 87.607 | 71.111 | 81.005 | 72.494 | 86.024 |
| `/api/match/alerts` | 200 | 1,220,308 | 158.724 | 201.608 | 163.865 | 205.894 | 166.641 | 208.801 |
| `/api/match/cohorts` | 200 | 320,512 | 46.327 | 93.904 | 48.691 | 60.892 | 52.056 | 58.794 |
| `/api/match/audit` | 200 | 21 | 15.788 | 20.077 | 16.467 | 18.310 | 17.090 | 22.078 |
| `/api/match/pressings` | 200 | 44,044 | 29.063 | 34.192 | 28.672 | 38.882 | 29.668 | 39.021 |
| `/api/library/pressings` | 200 | 51,627 | 27.191 | 30.306 | 26.685 | 32.646 | 28.740 | 32.881 |
| `/api/library/completeness/listings` | 200 | 93,213 | 56.075 | 139.334 | 58.461 | 145.727 | 58.148 | 118.974 |
| `/api/library/completeness/history` | 200 | 88 | 19.162 | 30.860 | 17.742 | 29.007 | 17.635 | 25.421 |
| `/api/library/readiness` | 200 | 199,731 | 139.202 | 146.057 | 138.169 | 154.354 | 140.365 | 172.579 |
| `/api/library/evidence/sources` | 200 | 382 | 13.087 | 17.783 | 13.145 | 18.841 | 14.002 | 16.459 |
| `/api/library/scoring-rules` | 200 | 8,217 | 13.570 | 16.161 | 13.780 | 28.526 | 14.600 | 20.623 |
| `/api/library/media-types` | 200 | 333 | 13.093 | 42.322 | 12.767 | 35.870 | 13.861 | 34.248 |
| `/api/library/components` | 200 | 2,163 | 12.657 | 24.356 | 12.706 | 32.981 | 13.594 | 35.494 |
| `/api/library/cohorts` | 200 | 186,185 | 44.475 | 58.926 | 44.267 | 84.768 | 45.919 | 56.053 |
| `/api/library/normalize/queue` | 200 | 347,611 | 204.791 | 228.557 | 208.720 | 233.746 | 211.079 | 222.837 |
| `/api/library/record-maintenance` | 200 | 92 | 19.023 | 26.659 | 18.733 | 32.453 | 20.339 | 81.584 |
| `/api/artists` | 200 | 233 | 14.081 | 26.187 | 13.722 | 22.386 | 14.737 | 23.577 |
| `/api/refresh/jobs` | 200 | 49 | 35.106 | 41.136 | 36.308 | 47.070 | 35.743 | 68.786 |
| `/api/refresh/activity` | 200 | 1,704 | 67.849 | 94.487 | 65.180 | 98.037 | 68.238 | 103.755 |

## Docker Review `:8521` HTTP/2

Same 55 routes, HTTP/2 only, throwaway cookie. Started `2026-12-21T09:59:03.572343+00:00`, finished `2026-12-21T10:00:25.725515+00:00`.

| Observation | Measured |
| --- | --- |
| Samples | 1,155 |
| Fails | **1** |
| Mixed p50 / p99 / p100 | 13.499 / 202.134 / 5012.591 ms |
| Success-only n / p50 / p99 / p100 | 1,154 / 13.453 / 201.048 / 222.083 ms |
| Mux p50 / fails | 144.262 ms / 0 |
| Failed sample | `/api/library/completeness/history` sample 8, HTTP 502, 0 bytes, **5,012.591 ms** |
| Retry after the bench | 5 / 5 HTTP/2 200, 10.9–28.2 ms |

The 5.0 s p100 is that one 502. The other 20 completeness-history samples on `:8521` returned 200 in 10.4–33.1 ms. Live `:8501` completeness-history stayed 200 on all 63 samples across the three protocols.

## Wire proof for the product walk

Before the percentile bench, one sequential walk hit all 55 paths on HTTP/1.1, HTTP/2, and HTTP/3: **165 / 165**. Each protocol: 54×200 and unauthenticated `/api/auth/me` 401. Walk times are single samples, not percentiles.

Capture `live-h1h2h3-product-walk-lo0.pcap` sha256 `e05eb3410e89f5755dd71bf0dcc1df5bbe22a0bf9ec0ad33020d2b6589abbba5` (52,618,448 bytes, 26,093 packets). The pcap stays on the measuring Mac; the hash is the repo record.

| Field | Result |
| --- | --- |
| TCP 8501 | 4,895 packets |
| UDP 8501 | 5,061 packets |
| NodePort 30443 | 0 |
| ALPN | 55 `h2,http/1.1`; 55 `h3,h3-29`; 55 `http/1.1` |
| SNI | `localhost` on 165 ClientHellos |
| TLS | supported_versions includes `0x0304`; selected cipher `TLS_AES_128_GCM_SHA256` (`0x1301`) |
| QUIC | version `0x00000001`; long-header types Initial `0` and Handshake `2`; 0-RTT type `1` count 0 |
| Decrypted GETs on 8501 | HTTP/1.1 55, HTTP/2 55, HTTP/3 55 |
| Caddy → Hypercorn `:8503` | one TCP connection; HTTP/2 preface `PRI * HTTP/2.0`; HTTP/1.1 requests 0; decoded HTTP/2 GET headers 163 of 165 walk GETs |

HTTP/3 stops at Caddy. The backend hop stays HTTP/2 cleartext.

## After the run

Live `:8501` still returned HTTP/1.1 200, HTTP/2 200, and HTTP/3 200 on `/api/health`. Docker `:8521` still returned HTTP/2 200. Isolated `:8511` stayed down. Operator owned copies stayed 68. Operator listing visibility stayed 16,094. Throwaway owned copies, collector rows, listing visibility, and the load-test identity were cleaned afterwards.
