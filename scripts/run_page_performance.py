#!/usr/bin/env python3
"""Live Collector Review page-by-page browser performance measurement.

Sequential Chrome measurements on https://localhost:8501. Captures DevTools
Performance traces, React commit profiling, LCP/CLS, scripted interaction
latency, JS heap before and after hydration, cold-cache versus warm-cache
loads, and main-thread long tasks. This is not a multi-VU load test.
"""

from __future__ import annotations

import argparse
import json
import math
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from playwright.sync_api import Browser, CDPSession, Page, sync_playwright

PAGES: tuple[tuple[str, str], ...] = (
    ("/login", "Sign in"),
    ("/home", "Home"),
    ("/collection", "My records"),
    ("/sales-by-pressing", "Market prices"),
    ("/refresh", "Keep data fresh"),
    ("/", "Review marketplace sales"),
    ("/artists", "Artists to track"),
    ("/match", "Match new listings"),
    ("/completeness", "Check listing completeness"),
    ("/data-quality", "Data quality & readiness"),
    ("/completeness-history", "Completeness history"),
    ("/refresh-history", "Refresh history & exports"),
    ("/pressings", "Manage pressings"),
    ("/pressing-contents", "Edit pressing contents"),
    ("/evidence", "Add pressing evidence"),
    ("/evidence-bulk", "Review evidence in bulk"),
    ("/guided-workflow", "Guided pressing workflow"),
    ("/normalize", "Normalize & clean data"),
    ("/scoring-rules", "Scoring rules"),
    ("/media-rules", "Media rules & defaults"),
    ("/record-maintenance", "Advanced record maintenance"),
)

INTERACTIONS: dict[str, tuple[str, str]] = {
    "/home": ("My collection door", "a[href='/collection']"),
    "/collection": ("Acquisition tab", "button[role='tab']:has-text('Acquisition')"),
    "/": ("History tab", "button[role='tab']:has-text('History')"),
    "/match": ("Completeness Alerts tab", "button[role='tab']:has-text('Completeness Alerts')"),
    "/refresh": ("Home nav", "a.nav-link[href='/home']"),
    "/sales-by-pressing": ("Home nav", "a.nav-link[href='/home']"),
}

INIT_SCRIPT = """
(() => {
  const metrics = {
    lcp: 0,
    cls: 0,
    longTasks: [],
    commits: [],
    paints: [],
  };
  window.__AUCTION_PERF__ = metrics;

  try {
    new PerformanceObserver((list) => {
      for (const entry of list.getEntries()) {
        metrics.lcp = entry.startTime;
      }
    }).observe({ type: 'largest-contentful-paint', buffered: true });
  } catch (err) {}

  try {
    new PerformanceObserver((list) => {
      for (const entry of list.getEntries()) {
        if (!entry.hadRecentInput) metrics.cls += entry.value;
      }
    }).observe({ type: 'layout-shift', buffered: true });
  } catch (err) {}

  try {
    new PerformanceObserver((list) => {
      for (const entry of list.getEntries()) {
        metrics.longTasks.push({
          start: entry.startTime,
          duration: entry.duration,
          name: entry.name,
        });
      }
    }).observe({ type: 'longtask', buffered: true });
  } catch (err) {}

  try {
    new PerformanceObserver((list) => {
      for (const entry of list.getEntries()) {
        metrics.paints.push({ name: entry.name, start: entry.startTime });
      }
    }).observe({ type: 'paint', buffered: true });
  } catch (err) {}

  const hook = {
    isDisabled: false,
    supportsFiber: true,
    renderers: new Map(),
    inject(renderer) {
      const id = this.renderers.size + 1;
      this.renderers.set(id, renderer);
      return id;
    },
    onCommitFiberRoot(_id, _root) {
      metrics.commits.push(performance.now());
    },
    onCommitFiberUnmount() {},
    onPostCommitFiberRoot() {},
    checkDCE() {},
  };
  const existing = window.__REACT_DEVTOOLS_GLOBAL_HOOK__;
  if (!existing) {
    window.__REACT_DEVTOOLS_GLOBAL_HOOK__ = hook;
  } else {
    const original = existing.onCommitFiberRoot;
    existing.onCommitFiberRoot = function (...args) {
      metrics.commits.push(performance.now());
      if (typeof original === 'function') return original.apply(this, args);
    };
  }
})();
"""


def nearest_rank(values: list[float], percentile: float) -> float:
    if not values:
        return float("nan")
    ordered = sorted(values)
    n = len(ordered)
    if percentile <= 0:
        return ordered[0]
    if percentile >= 100:
        return ordered[-1]
    rank = math.ceil((percentile / 100.0) * n)
    rank = min(max(rank, 1), n)
    return ordered[rank - 1]


def heap_usage(cdp: CDPSession) -> dict[str, int]:
    raw = cdp.send("Runtime.getHeapUsage")
    return {
        "used_bytes": int(raw.get("usedSize", 0)),
        "total_bytes": int(raw.get("totalSize", 0)),
    }


def summarize_trace(events: list[dict[str, Any]]) -> dict[str, Any]:
    main_thread_ids: set[tuple[int, int]] = set()
    for event in events:
        if event.get("name") == "thread_name" and event.get("args", {}).get("name") == "CrRendererMain":
            main_thread_ids.add((int(event.get("pid", 0)), int(event.get("tid", 0))))
    buckets = {
        "script_ms": 0.0,
        "layout_ms": 0.0,
        "paint_ms": 0.0,
        "parse_ms": 0.0,
        "other_ms": 0.0,
    }
    long_tasks = 0
    longest_ms = 0.0
    counted = 0
    for event in events:
        if event.get("ph") != "X":
            continue
        pid_tid = (int(event.get("pid", 0)), int(event.get("tid", 0)))
        if main_thread_ids and pid_tid not in main_thread_ids:
            continue
        dur_ms = float(event.get("dur", 0)) / 1000.0
        if dur_ms <= 0:
            continue
        counted += 1
        name = str(event.get("name", ""))
        if dur_ms >= 50:
            long_tasks += 1
            longest_ms = max(longest_ms, dur_ms)
        if name in {"EvaluateScript", "FunctionCall", "v8.compile", "V8.Compile", "RunMicrotasks"}:
            buckets["script_ms"] += dur_ms
        elif name in {"Layout", "UpdateLayoutTree", "RecalculateStyles"}:
            buckets["layout_ms"] += dur_ms
        elif name in {"Paint", "CompositeLayers", "PaintImage"}:
            buckets["paint_ms"] += dur_ms
        elif name in {"ParseHTML", "ParseAuthorStyleSheet"}:
            buckets["parse_ms"] += dur_ms
        else:
            buckets["other_ms"] += dur_ms
    return {
        "events": counted,
        "long_tasks_ge_50ms": long_tasks,
        "longest_task_ms": round(longest_ms, 3),
        **{key: round(value, 3) for key, value in buckets.items()},
    }


class TraceCollector:
    def __init__(self, cdp: CDPSession) -> None:
        self.cdp = cdp
        self.events: list[dict[str, Any]] = []
        self._done = False
        cdp.on("Tracing.dataCollected", self._on_data)
        cdp.on("Tracing.tracingComplete", self._on_complete)

    def _on_data(self, payload: dict[str, Any]) -> None:
        values = payload.get("value") or []
        self.events.extend(values)

    def _on_complete(self, _payload: dict[str, Any]) -> None:
        self._done = True

    def start(self) -> None:
        self.events = []
        self._done = False
        self.cdp.send(
            "Tracing.start",
            {
                "categories": ",".join(
                    [
                        "devtools.timeline",
                        "disabled-by-default-devtools.timeline",
                        "v8",
                        "blink.user_timing",
                        "loading",
                        "latencyInfo",
                    ]
                ),
                "options": "sampling-frequency=10000",
                "transferMode": "ReportEvents",
            },
        )

    def stop(self, page: Page, timeout_s: float = 15.0) -> list[dict[str, Any]]:
        self.cdp.send("Tracing.end")
        deadline = time.time() + timeout_s
        while not self._done and time.time() < deadline:
            page.wait_for_timeout(50)
        return list(self.events)


def wait_hydrated(page: Page, path: str) -> None:
    page.wait_for_selector("#root", timeout=20000)
    if path == "/login":
        page.wait_for_selector(".login-card", timeout=20000)
        return
    page.wait_for_function(
        """() => {
          const root = document.getElementById('root');
          if (!root || root.childElementCount === 0) return false;
          const boot = document.querySelector('.boot');
          return !boot;
        }""",
        timeout=30000,
    )


def collect_page_metrics(page: Page) -> dict[str, Any]:
    nav = page.evaluate(
        """() => {
          const nav = performance.getEntriesByType('navigation')[0];
          const paints = performance.getEntriesByType('paint');
          const resources = performance.getEntriesByType('resource');
          const cached = resources.filter((entry) => entry.transferSize === 0 && entry.decodedBodySize > 0);
          return {
            ttfb_ms: nav ? nav.responseStart : null,
            dom_content_loaded_ms: nav ? nav.domContentLoadedEventEnd : null,
            load_event_ms: nav ? nav.loadEventEnd : null,
            transfer_bytes: nav ? nav.transferSize : null,
            encoded_bytes: nav ? nav.encodedBodySize : null,
            resource_count: resources.length,
            cached_resource_count: cached.length,
            paints,
          };
        }"""
    )
    perf = page.evaluate("() => window.__AUCTION_PERF__")
    long_tasks = perf.get("longTasks") or []
    commits = perf.get("commits") or []
    return {
        "lcp_ms": round(float(perf.get("lcp") or 0), 3),
        "cls": round(float(perf.get("cls") or 0), 4),
        "long_task_count": len(long_tasks),
        "long_task_total_ms": round(sum(float(item["duration"]) for item in long_tasks), 3),
        "long_task_max_ms": round(max((float(item["duration"]) for item in long_tasks), default=0.0), 3),
        "react_commits": len(commits),
        "react_first_commit_ms": round(float(commits[0]), 3) if commits else None,
        "react_last_commit_ms": round(float(commits[-1]), 3) if commits else None,
        "react_commit_span_ms": round(float(commits[-1] - commits[0]), 3) if len(commits) >= 2 else 0.0,
        **nav,
    }


def measure_load(
    *,
    browser: Browser,
    base: str,
    path: str,
    cookie: str | None,
    cache_disabled: bool,
    trace_path: Path,
) -> dict[str, Any]:
    context = browser.new_context(
        ignore_https_errors=True,
        viewport={"width": 1440, "height": 900},
        service_workers="block",
    )
    if cookie and path != "/login":
        context.add_cookies(
            [
                {
                    "name": "auction_etl_session",
                    "value": cookie,
                    "url": base,
                    "secure": True,
                    "httpOnly": True,
                    "sameSite": "Lax",
                }
            ]
        )
    context.add_init_script(INIT_SCRIPT)
    page = context.new_page()
    cdp = context.new_cdp_session(page)
    cdp.send("Network.enable")
    cdp.send("Network.setCacheDisabled", {"cacheDisabled": cache_disabled})
    if cache_disabled:
        cdp.send("Network.clearBrowserCache")
    tracer = TraceCollector(cdp)
    tracer.start()
    heap_blank = heap_usage(cdp)
    started = time.perf_counter()
    page.goto(base + path, wait_until="domcontentloaded", timeout=45000)
    heap_before = heap_usage(cdp)
    wait_hydrated(page, path)
    try:
        page.wait_for_load_state("networkidle", timeout=20000)
    except Exception:
        pass
    page.wait_for_timeout(400)
    wall_ms = (time.perf_counter() - started) * 1000.0
    heap_after = heap_usage(cdp)
    metrics = collect_page_metrics(page)
    events = tracer.stop(page)
    trace_path.write_text(json.dumps({"traceEvents": events}), encoding="utf-8")
    title = page.title()
    url = page.url
    heading = page.locator("h1").first.text_content() if page.locator("h1").count() else ""
    context.close()
    return {
        "path": path,
        "cache": "cold" if cache_disabled else "warm",
        "final_url": url,
        "title": title,
        "heading": heading or "",
        "wall_ms": round(wall_ms, 3),
        "heap_blank_used_bytes": heap_blank["used_bytes"],
        "heap_before_hydration_used_bytes": heap_before["used_bytes"],
        "heap_after_hydration_used_bytes": heap_after["used_bytes"],
        "heap_hydration_delta_bytes": heap_after["used_bytes"] - heap_before["used_bytes"],
        "metrics": metrics,
        "trace": summarize_trace(events),
        "trace_file": str(trace_path),
        "trace_events": len(events),
    }


def measure_warm_reload(
    *,
    browser: Browser,
    base: str,
    path: str,
    cookie: str | None,
    trace_path: Path,
) -> dict[str, Any]:
    context = browser.new_context(
        ignore_https_errors=True,
        viewport={"width": 1440, "height": 900},
        service_workers="block",
    )
    if cookie and path != "/login":
        context.add_cookies(
            [
                {
                    "name": "auction_etl_session",
                    "value": cookie,
                    "url": base,
                    "secure": True,
                    "httpOnly": True,
                    "sameSite": "Lax",
                }
            ]
        )
    context.add_init_script(INIT_SCRIPT)
    page = context.new_page()
    cdp = context.new_cdp_session(page)
    cdp.send("Network.enable")
    cdp.send("Network.setCacheDisabled", {"cacheDisabled": False})
    page.goto(base + path, wait_until="domcontentloaded", timeout=45000)
    wait_hydrated(page, path)
    try:
        page.wait_for_load_state("networkidle", timeout=20000)
    except Exception:
        pass
    page.evaluate("() => { window.__AUCTION_PERF__.commits = []; window.__AUCTION_PERF__.longTasks = []; window.__AUCTION_PERF__.cls = 0; window.__AUCTION_PERF__.lcp = 0; }")
    tracer = TraceCollector(cdp)
    tracer.start()
    started = time.perf_counter()
    page.reload(wait_until="domcontentloaded", timeout=45000)
    heap_before = heap_usage(cdp)
    wait_hydrated(page, path)
    try:
        page.wait_for_load_state("networkidle", timeout=20000)
    except Exception:
        pass
    page.wait_for_timeout(400)
    wall_ms = (time.perf_counter() - started) * 1000.0
    heap_after = heap_usage(cdp)
    metrics = collect_page_metrics(page)
    events = tracer.stop(page)
    trace_path.write_text(json.dumps({"traceEvents": events}), encoding="utf-8")
    context.close()
    return {
        "path": path,
        "cache": "warm",
        "wall_ms": round(wall_ms, 3),
        "heap_before_hydration_used_bytes": heap_before["used_bytes"],
        "heap_after_hydration_used_bytes": heap_after["used_bytes"],
        "heap_hydration_delta_bytes": heap_after["used_bytes"] - heap_before["used_bytes"],
        "metrics": metrics,
        "trace": summarize_trace(events),
        "trace_file": str(trace_path),
        "trace_events": len(events),
    }


def measure_interaction(
    *,
    browser: Browser,
    base: str,
    path: str,
    cookie: str,
    label: str,
    selector: str,
) -> dict[str, Any]:
    context = browser.new_context(
        ignore_https_errors=True,
        viewport={"width": 1440, "height": 900},
        service_workers="block",
    )
    context.add_cookies(
        [
            {
                "name": "auction_etl_session",
                "value": cookie,
                "url": base,
                "secure": True,
                "httpOnly": True,
                "sameSite": "Lax",
            }
        ]
    )
    context.add_init_script(INIT_SCRIPT)
    page = context.new_page()
    page.goto(base + path, wait_until="domcontentloaded", timeout=45000)
    wait_hydrated(page, path)
    try:
        page.wait_for_load_state("networkidle", timeout=20000)
    except Exception:
        pass
    page.evaluate(
        "() => { window.__AUCTION_PERF__.longTasks = []; window.__AUCTION_PERF__.commits = []; }"
    )
    locator = page.locator(selector).first
    locator.wait_for(timeout=15000)
    started = time.perf_counter()
    locator.click()
    page.evaluate(
        "() => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve)))"
    )
    paint_ms = (time.perf_counter() - started) * 1000.0
    try:
        page.wait_for_load_state("networkidle", timeout=15000)
    except Exception:
        pass
    settled_ms = (time.perf_counter() - started) * 1000.0
    page.wait_for_timeout(200)
    perf = page.evaluate("() => window.__AUCTION_PERF__")
    long_tasks = perf.get("longTasks") or []
    commits = perf.get("commits") or []
    final_url = page.url
    context.close()
    return {
        "path": path,
        "label": label,
        "selector": selector,
        "paint_ms": round(paint_ms, 3),
        "settled_ms": round(settled_ms, 3),
        "final_url": final_url,
        "react_commits": len(commits),
        "long_task_count": len(long_tasks),
        "long_task_max_ms": round(max((float(item["duration"]) for item in long_tasks), default=0.0), 3),
    }


def default_interaction(path: str) -> tuple[str, str]:
    if path in INTERACTIONS:
        return INTERACTIONS[path]
    return ("Home nav", "a.nav-link[href='/home']")


def cls_budget(path: str, budgets: dict[str, Any]) -> float:
    by_path = budgets["cls_max_by_path"]
    if path in by_path:
        return float(by_path[path])
    return float(by_path["default"])


def check_against_baseline(result: dict[str, Any], baseline: dict[str, Any]) -> list[str]:
    budgets = baseline["budgets"]
    failures: list[str] = []
    cold_by_path = {row["path"]: row for row in result["cold"]}
    warm_by_path = {row["path"]: row for row in result["warm"]}
    for page in baseline["pages"]:
        path = page["path"]
        cold = cold_by_path.get(path)
        warm = warm_by_path.get(path)
        if cold is None or warm is None:
            failures.append(f"{path}: missing cold or warm row")
            continue
        cold_metrics = cold["metrics"] if "metrics" in cold else cold
        warm_metrics = warm["metrics"] if "metrics" in warm else warm
        lcp = float(cold_metrics["lcp_ms"])
        cls = float(cold_metrics["cls"])
        wall = float(cold["wall_ms"])
        long_task = float(cold_metrics["long_task_max_ms"])
        if lcp > float(budgets["lcp_ms_max"]):
            failures.append(f"{path}: cold LCP {lcp} ms > {budgets['lcp_ms_max']}")
        if cls > cls_budget(path, budgets):
            failures.append(f"{path}: cold CLS {cls} > {cls_budget(path, budgets)}")
        if wall > float(budgets["cold_wall_ms_max"]):
            failures.append(f"{path}: cold wall {wall} ms > {budgets['cold_wall_ms_max']}")
        if long_task > float(budgets["long_task_max_ms"]):
            failures.append(
                f"{path}: cold long task {long_task} ms > {budgets['long_task_max_ms']}"
            )
        warm_lcp = float(warm_metrics["lcp_ms"])
        if warm_lcp > float(budgets["lcp_ms_max"]):
            failures.append(f"{path}: warm LCP {warm_lcp} ms > {budgets['lcp_ms_max']}")
    for row in result["interactions"]:
        if row.get("error"):
            failures.append(f"{row['path']}: interaction error {row['error']}")
            continue
        settled = float(row["settled_ms"])
        if settled > float(budgets["interaction_settled_ms_max"]):
            failures.append(
                f"{row['path']}: interaction {settled} ms > {budgets['interaction_settled_ms_max']}"
            )
    return failures


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default="https://localhost:8501")
    parser.add_argument("--cookie-file", default="/tmp/auction-page-perf/session.cookie")
    parser.add_argument("--out-dir", default="/tmp/auction-page-perf")
    parser.add_argument("--check", action="store_true")
    parser.add_argument(
        "--baseline",
        default=str(Path(__file__).resolve().parents[1] / "docs" / "page-performance.json"),
    )
    parser.add_argument("--result", default="")
    args = parser.parse_args()

    if args.check:
        result_path = Path(args.result or Path(args.out_dir) / "page-performance.json")
        result = json.loads(result_path.read_text(encoding="utf-8"))
        baseline = json.loads(Path(args.baseline).read_text(encoding="utf-8"))
        failures = check_against_baseline(result, baseline)
        print(json.dumps({"failures": failures, "ok": not failures}, indent=2))
        raise SystemExit(1 if failures else 0)

    out_dir = Path(args.out_dir)
    trace_dir = out_dir / "traces"
    out_dir.mkdir(parents=True, exist_ok=True)
    trace_dir.mkdir(parents=True, exist_ok=True)
    cookie = Path(args.cookie_file).read_text(encoding="utf-8").strip()

    started = datetime.now(timezone.utc).isoformat()
    cold_rows: list[dict[str, Any]] = []
    warm_rows: list[dict[str, Any]] = []
    interactions: list[dict[str, Any]] = []

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            channel="chrome",
            headless=True,
            args=["--enable-precise-memory-info"],
        )
        for path, label in PAGES:
            slug = "login" if path == "/login" else path.strip("/").replace("/", "-") or "review"
            print(f"cold {path}", flush=True)
            cold_rows.append(
                {
                    "label": label,
                    **measure_load(
                        browser=browser,
                        base=args.base,
                        path=path,
                        cookie=cookie,
                        cache_disabled=True,
                        trace_path=trace_dir / f"{slug}-cold.json",
                    ),
                }
            )
            print(f"warm {path}", flush=True)
            warm_rows.append(
                {
                    "label": label,
                    **measure_warm_reload(
                        browser=browser,
                        base=args.base,
                        path=path,
                        cookie=cookie,
                        trace_path=trace_dir / f"{slug}-warm.json",
                    ),
                }
            )
            if path != "/login":
                interaction_label, selector = default_interaction(path)
                print(f"interact {path} {interaction_label}", flush=True)
                try:
                    interactions.append(
                        measure_interaction(
                            browser=browser,
                            base=args.base,
                            path=path,
                            cookie=cookie,
                            label=interaction_label,
                            selector=selector,
                        )
                    )
                except Exception as exc:
                    interactions.append(
                        {
                            "path": path,
                            "label": interaction_label,
                            "selector": selector,
                            "error": str(exc),
                        }
                    )
            partial = {
                "generated_at": started,
                "base": args.base,
                "cold": cold_rows,
                "warm": warm_rows,
                "interactions": interactions,
            }
            (out_dir / "page-performance.partial.json").write_text(
                json.dumps(partial, indent=2),
                encoding="utf-8",
            )
        browser.close()

    payload = {
        "generated_at": started,
        "finished_at": datetime.now(timezone.utc).isoformat(),
        "base": args.base,
        "account": "live collector session",
        "note": "Sequential live page measurement. Not a multi-VU load test.",
        "pages": [{"path": path, "label": label} for path, label in PAGES],
        "cold": cold_rows,
        "warm": warm_rows,
        "interactions": interactions,
    }
    out_path = out_dir / "page-performance.json"
    out_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(json.dumps({"out": str(out_path), "pages": len(PAGES)}, indent=2))


if __name__ == "__main__":
    main()
