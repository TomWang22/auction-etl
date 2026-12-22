# Live Collector Review page performance

Generated: `2026-12-22`
Live door: `https://localhost:8501`
Viewport: 1440×900 Google Chrome headless
SPA served: `index-DMHqdPhw.js` / `index-C6LLpQYa.css`
Account: live collector session on the local warehouse. Sequential page loads only.

This is the page-by-page browser artifact. Transport GET percentiles stay in [`transport-benchmark.md`](transport-benchmark.md). Compact numbers: [`page-performance.json`](page-performance.json). Replay: `uv run python scripts/run_page_performance.py`. Regression check: `uv run python scripts/run_page_performance.py --check --result /tmp/auction-page-perf/page-performance.json`.

Wall times include a 400 ms settle after hydration so LCP, CLS, and long tasks can finish. Cold cache disables the browser HTTP cache. Warm cache reloads the same page with cache enabled.

## Method

| Measurement | How it was taken |
| --- | --- |
| Chrome DevTools Performance traces | CDP `Tracing.start` with `devtools.timeline`, V8, and blink categories. 42 traces, cold and warm, one per page. Summaries below; raw traces stayed on the measuring Mac. |
| React Profiler | Production bundle has no `<Profiler>`. Commit counts come from the React DevTools hook `onCommitFiberRoot` on the live SPA. |
| LCP and CLS | `PerformanceObserver` for `largest-contentful-paint` and `layout-shift`. CLS ignores recent input. |
| Scripted interactions | Playwright click, then double `requestAnimationFrame` for paint, then network idle for settle. |
| JS heap | CDP `Runtime.getHeapUsage` after DOMContentLoaded and again after hydration. |
| Cold vs warm | New context with cache disabled, then a cached reload in a fresh context. |
| Main thread / long tasks | `longtask` observer plus main-thread trace tasks ≥ 50 ms. |
| Regression | Budgets in `page-performance.json`. `--check` fails the run when a later measurement crosses them. |

## Page results

LCP and wall times are milliseconds. Heap is MB used JS heap. Trace script is main-thread script time from the cold DevTools trace.

| Path | Page | Cold LCP | Warm LCP | Cold CLS | Warm CLS | Cold wall | Warm wall | Heap before | Heap after | React commits | Long task max | Trace script |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `/login` | Sign in | 176 | 40 | 0.0001 | 0.0000 | 1168 | 922 | 3.72 | 4.80 | 1 | 0 | 14.4 |
| `/home` | Home | 220 | 56 | 0.0072 | 0.0000 | 1137 | 938 | 3.67 | 4.95 | 2 | 0 | 17.7 |
| `/collection` | My collection | 196 | 68 | 0.0406 | 0.0400 | 1210 | 1078 | 3.67 | 11.81 | 15 | 0 | 92.1 |
| `/sales-by-pressing` | Sales by pressing | 204 | 60 | 0.1868 | 0.0776 | 1235 | 1092 | 3.67 | 5.42 | 4 | 0 | 28.3 |
| `/refresh` | Refresh marketplace sales | 276 | 84 | 0.0482 | 0.0482 | 1235 | 1107 | 3.67 | 12.43 | 16 | 63 | 151.5 |
| `/` | Review marketplace sales | 328 | 68 | 0.1739 | 0.1739 | 2662 | 1405 | 3.66 | 11.65 | 16 | 0 | 140.5 |
| `/artists` | Artists to track | 272 | 80 | 0.0312 | 0.0279 | 1220 | 1003 | 3.67 | 8.37 | 12 | 0 | 119.7 |
| `/match` | Match new listings | 224 | 76 | 0.0003 | 0.0003 | 1321 | 1200 | 3.66 | 10.24 | 16 | 0 | 113.2 |
| `/completeness` | Check listing completeness | 256 | 88 | 0.0005 | 0.0000 | 1398 | 1233 | 3.67 | 10.06 | 13 | 0 | 100.1 |
| `/data-quality` | Data quality & readiness | 376 | 224 | 0.0707 | 0.0701 | 1247 | 1119 | 3.67 | 11.31 | 13 | 0 | 113.6 |
| `/completeness-history` | Completeness history | 320 | 72 | 0.0085 | 0.0085 | 1306 | 1137 | 3.66 | 10.21 | 13 | 51 | 109.5 |
| `/refresh-history` | Refresh history & exports | 276 | 72 | 0.0605 | 0.0459 | 1379 | 1073 | 3.67 | 13.09 | 16 | 95 | 182.1 |
| `/pressings` | Manage pressings | 204 | 76 | 0.0005 | 0.0000 | 1132 | 992 | 3.67 | 10.57 | 13 | 0 | 94.1 |
| `/pressing-contents` | Edit pressing contents | 208 | 72 | 0.0018 | 0.0000 | 1133 | 984 | 3.67 | 8.52 | 13 | 0 | 85.7 |
| `/evidence` | Add pressing evidence | 220 | 76 | 0.0005 | 0.0000 | 1209 | 987 | 3.67 | 7.76 | 11 | 0 | 81.7 |
| `/evidence-bulk` | Review evidence in bulk | 272 | 80 | 0.0005 | 0.0000 | 1196 | 995 | 3.67 | 9.52 | 13 | 0 | 102.7 |
| `/guided-workflow` | Guided pressing workflow | 236 | 72 | 0.0053 | 0.0000 | 1205 | 1011 | 3.67 | 10.88 | 13 | 0 | 103.3 |
| `/normalize` | Normalize & clean data | 228 | 80 | 0.0054 | 0.0000 | 1353 | 1181 | 3.67 | 10.85 | 13 | 0 | 113.0 |
| `/scoring-rules` | Scoring rules | 208 | 84 | 0.0018 | 0.0000 | 1189 | 998 | 3.67 | 8.90 | 14 | 0 | 91.3 |
| `/media-rules` | Media rules & defaults | 212 | 76 | 0.0378 | 0.0241 | 1149 | 999 | 3.67 | 7.81 | 11 | 0 | 85.2 |
| `/record-maintenance` | Advanced record maintenance | 296 | 72 | 0.0101 | 0.0085 | 1229 | 983 | 3.67 | 8.19 | 9 | 0 | 87.5 |

Cold LCP stayed between **176 ms** and **376 ms**. Warm LCP dropped on every page; Home went from 220 ms to 56 ms. Warm TTFB was about 5–11 ms.

## CLS

Two pages sit above the 0.10 “good” line:

- `/sales-by-pressing` cold CLS **0.1868**. Filter field and muted copy move after `/api/analytics/pressings` returns.
- `/` Review cold and warm CLS **0.1739**. The AG Grid viewport shrinks when the listing detail pane opens.

`/collection` CLS **0.0406** comes from chart cards moving after shelf stats arrive. `/refresh` CLS **0.0482** comes from marketplace cards and the scrape legend.

## Long tasks and main thread

Cold long tasks ≥ 50 ms appeared on three pages:

| Path | Observer max | Trace longest task | Trace script | Trace layout |
| --- | ---: | ---: | ---: | ---: |
| `/refresh-history` | 95 ms | 95.3 ms | 182.1 ms | 126.7 ms |
| `/refresh` | 63 ms | 63.7 ms | 151.5 ms | 95.3 ms |
| `/completeness-history` | 51 ms | 51.2 ms | 109.5 ms | 50.7 ms |

Warm reloads recorded **0** long tasks. Login and Home cold traces stayed under 50 ms. Review `/` cold wall **2,662 ms** waited on Yahoo thumbnail fetches of about 1.5 s; LCP was still **328 ms**.

## Heap

Before hydration, cold pages sat near **3.67 MB**. After hydration:

- Home **4.95 MB**
- My collection **11.81 MB**
- Review **11.65 MB**
- Refresh history **13.09 MB**

The 1.5 MB JS bundle is the shared cost. Grid pages add the rest after data arrives.

## Scripted interactions

| Path | Action | Paint | Settled | React commits |
| --- | --- | ---: | ---: | ---: |
| `/home` | My collection door | 68.9 | 69.5 | 14 |
| `/collection` | Acquisition tab | 52.6 | 53.3 | 13 |
| `/sales-by-pressing` | Home nav | 74.5 | 75.2 | 2 |
| `/refresh` | Home nav | 51.2 | 51.8 | 3 |
| `/` | History tab | 86.5 | 87.9 | 5 |
| `/artists` | Home nav | 51.4 | 52.3 | 3 |
| `/match` | Completeness Alerts tab | 85.6 | 86.3 | 2 |
| `/completeness` | Home nav | 89.8 | 90.6 | 3 |
| `/data-quality` | Home nav | 69.3 | 70.5 | 3 |
| `/completeness-history` | Home nav | 98.2 | 99.0 | 3 |
| `/refresh-history` | Home nav | 91.9 | 92.6 | 3 |
| `/pressings` | Home nav | 39.8 | 40.5 | 3 |
| `/pressing-contents` | Home nav | 83.6 | 84.3 | 3 |
| `/evidence` | Home nav | 41.9 | 42.5 | 3 |
| `/evidence-bulk` | Home nav | 81.7 | 82.6 | 3 |
| `/guided-workflow` | Home nav | 51.0 | 51.7 | 3 |
| `/normalize` | Home nav | 83.5 | 84.2 | 3 |
| `/scoring-rules` | Home nav | 41.5 | 42.3 | 4 |
| `/media-rules` | Home nav | 80.8 | 81.7 | 3 |
| `/record-maintenance` | Home nav | 92.3 | 93.1 | 3 |

All 20 interactions settled under **100 ms**. Slowest: Completeness history → Home, **99.0 ms**.

## Regression budgets

| Check | Budget |
| --- | --- |
| Cold and warm LCP | ≤ 1,000 ms |
| CLS default | ≤ 0.10 |
| CLS `/sales-by-pressing` and `/` | ≤ 0.22 |
| Cold wall | ≤ 4,000 ms |
| Long task max | ≤ 150 ms |
| Interaction settle | ≤ 250 ms |

The 22 Dec 2026 run passed these budgets. `/sales-by-pressing` and `/` remain the CLS exceptions inside the wider 0.22 cap.
