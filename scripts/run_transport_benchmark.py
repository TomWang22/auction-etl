#!/usr/bin/env python3
"""Product-wide Collector Review transport benchmark.

Sequential GETs across SPA shells, assets, and collector APIs on HTTP/1.1,
HTTP/2, and HTTP/3. Nearest-rank percentiles, no interpolation, p100 = max.
Uses throwaway loadtest@example.invalid only. Does not load-test as a
multi-VU k6 ramp.
"""

from __future__ import annotations

import argparse
import json
import math
import subprocess
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

CURL = "/opt/homebrew/opt/curl/bin/curl"
PROTOCOLS = (
    ("http1", "--http1.1", "1.1"),
    ("http2", "--http2", "2"),
    ("http3", "--http3-only", "3"),
)

SPA_PATHS = (
    "/",
    "/home",
    "/collection",
    "/refresh",
    "/artists",
    "/match",
    "/completeness",
    "/sales-by-pressing",
    "/data-quality",
    "/completeness-history",
    "/refresh-history",
    "/pressings",
    "/pressing-contents",
    "/evidence",
    "/evidence-bulk",
    "/guided-workflow",
    "/normalize",
    "/scoring-rules",
    "/media-rules",
    "/record-maintenance",
)

ASSET_PATHS = (
    "/assets/index-DMHqdPhw.js",
    "/assets/index-C6LLpQYa.css",
)

UNAUTH_APIS = (
    ("/api/health", "200"),
    ("/api/nav", "200"),
    ("/api/auth/me", "401"),
)

AUTH_APIS = (
    "/api/auth/me",
    "/api/collection/shelf",
    "/api/collection/acquisition",
    "/api/collection/spend?grain=month",
    "/api/collection/stats?grain=year",
    "/api/review/listings?limit=50&tab=recent",
    "/api/review/facets",
    "/api/review/listings/{marketplace}/{listing_id}",
    "/api/review/listings/{marketplace}/{listing_id}/insights",
    "/api/analytics/pressings",
    "/api/analytics/pressings/sales?catalog_number=MR%203037&limit=20",
    "/api/match/queue",
    "/api/match/alerts",
    "/api/match/cohorts",
    "/api/match/audit",
    "/api/match/pressings",
    "/api/library/pressings",
    "/api/library/completeness/listings",
    "/api/library/completeness/history",
    "/api/library/readiness",
    "/api/library/evidence/sources",
    "/api/library/scoring-rules",
    "/api/library/media-types",
    "/api/library/components",
    "/api/library/cohorts",
    "/api/library/normalize/queue",
    "/api/library/record-maintenance",
    "/api/artists",
    "/api/refresh/jobs",
    "/api/refresh/activity",
)

MUX_PATHS = (
    "/api/health",
    "/api/nav",
    "/api/auth/me",
    "/home",
    "/assets/index-C6LLpQYa.css",
    "/api/collection/shelf",
    "/api/review/listings?limit=50&tab=recent",
    "/api/match/queue",
    "/api/artists",
)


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


def dist_ms(values: list[float]) -> dict[str, float | int]:
    if not values:
        return {"n": 0}
    ordered = sorted(values)
    return {
        "n": len(ordered),
        "min": round(ordered[0], 3),
        "p50": round(nearest_rank(ordered, 50), 3),
        "p90": round(nearest_rank(ordered, 90), 3),
        "p95": round(nearest_rank(ordered, 95), 3),
        "p99": round(nearest_rank(ordered, 99), 3),
        "p99.9": round(nearest_rank(ordered, 99.9), 3),
        "p100": round(ordered[-1], 3),
        "mean": round(sum(ordered) / len(ordered), 3),
    }


def curl_get(
    *,
    base: str,
    resolve: str,
    path: str,
    proto_flag: str,
    cookie: str | None,
    body_path: Path,
) -> dict[str, object]:
    cmd = [
        CURL,
        "-sk",
        proto_flag,
        "--resolve",
        resolve,
        "-o",
        str(body_path),
        "-w",
        "%{http_code} %{http_version} %{size_download} %{time_total}",
    ]
    if cookie:
        cmd.extend(["-H", f"Cookie: auction_etl_session={cookie}"])
    cmd.append(base + path)
    started = time.perf_counter()
    proc = subprocess.run(cmd, check=False, capture_output=True, text=True)
    wall_ms = (time.perf_counter() - started) * 1000.0
    parts = (proc.stdout or "").strip().split(" ")
    while len(parts) < 4:
        parts.append("")
    time_total_s = float(parts[3]) if parts[3] else wall_ms / 1000.0
    return {
        "path": path,
        "exit": proc.returncode,
        "status": parts[0],
        "version": parts[1],
        "bytes": int(float(parts[2])) if parts[2] else 0,
        "time_ms": round(time_total_s * 1000.0, 3),
        "stderr": (proc.stderr or "").strip(),
    }


def build_routes(listing_marketplace: str, listing_id: str) -> list[dict[str, object]]:
    routes: list[dict[str, object]] = []
    for path in SPA_PATHS:
        routes.append(
            {
                "path": path,
                "auth": False,
                "expect": "200",
                "surface": "spa",
            }
        )
    for path in ASSET_PATHS:
        routes.append(
            {
                "path": path,
                "auth": False,
                "expect": "200",
                "surface": "asset",
            }
        )
    for path, expect in UNAUTH_APIS:
        routes.append(
            {
                "path": path,
                "auth": False,
                "expect": expect,
                "surface": "unauth",
            }
        )
    for path in AUTH_APIS:
        filled = path.format(
            marketplace=listing_marketplace,
            listing_id=listing_id,
        )
        routes.append(
            {
                "path": filled,
                "auth": True,
                "expect": "200",
                "surface": "api",
            }
        )
    return routes


def route_key(row: dict[str, object]) -> tuple[str, str, str]:
    return (str(row["path"]), str(row["expect"]), str(row["surface"]))


def summarize(samples: list[dict[str, object]]) -> dict[str, object]:
    by_route: dict[tuple[str, str, str], dict[str, list[float]]] = defaultdict(
        lambda: defaultdict(list)
    )
    by_proto: dict[str, list[float]] = defaultdict(list)
    fails = 0
    versions: dict[str, set[str]] = defaultdict(set)
    bytes_by_route: dict[tuple[str, str, str], int] = {}
    for row in samples:
        proto = str(row["protocol"])
        key = route_key(row)
        ok = (
            int(row["exit"]) == 0
            and str(row["status"]) == str(row["expect"])
            and str(row["version"]) == str(row["expect_version"])
        )
        if not ok:
            fails += 1
        ms = float(row["time_ms"])
        by_route[key][proto].append(ms)
        by_proto[proto].append(ms)
        versions[proto].add(str(row["version"]))
        bytes_by_route[key] = int(row["bytes"])
    route_rows = []
    for key, proto_map in by_route.items():
        path, expect, surface = key
        route_rows.append(
            {
                "path": path,
                "expect": expect,
                "surface": surface,
                "bytes": bytes_by_route.get(key, 0),
                "http1": dist_ms(proto_map.get("http1", [])),
                "http2": dist_ms(proto_map.get("http2", [])),
                "http3": dist_ms(proto_map.get("http3", [])),
            }
        )
    return {
        "fails": fails,
        "n": len(samples),
        "versions": {key: sorted(value) for key, value in versions.items()},
        "mixed": {proto: dist_ms(vals) for proto, vals in by_proto.items()},
        "routes": route_rows,
    }


def run_sequential(
    *,
    base: str,
    resolve: str,
    cookie: str,
    routes: list[dict[str, object]],
    protocols: tuple[tuple[str, str, str], ...],
    warmup: int,
    samples: int,
    body_path: Path,
) -> list[dict[str, object]]:
    measured: list[dict[str, object]] = []
    for route in routes:
        path = str(route["path"])
        auth = bool(route["auth"])
        expect = str(route["expect"])
        for _ in range(warmup):
            for _name, flag, _ver in protocols:
                curl_get(
                    base=base,
                    resolve=resolve,
                    path=path,
                    proto_flag=flag,
                    cookie=cookie if auth else None,
                    body_path=body_path,
                )
        for sample_idx in range(samples):
            for name, flag, ver in protocols:
                result = curl_get(
                    base=base,
                    resolve=resolve,
                    path=path,
                    proto_flag=flag,
                    cookie=cookie if auth else None,
                    body_path=body_path,
                )
                measured.append(
                    {
                        **result,
                        "protocol": name,
                        "expect": expect,
                        "expect_version": ver,
                        "surface": route["surface"],
                        "sample": sample_idx,
                    }
                )
    return measured


def run_mux(
    *,
    base: str,
    resolve: str,
    cookie: str,
    proto_flag: str,
    expect_version: str,
    repeats: int,
    out_dir: Path,
) -> dict[str, object]:
    walls: list[float] = []
    fails = 0
    versions: set[str] = set()
    for i in range(repeats):
        cmd = [
            CURL,
            "-sk",
            proto_flag,
            "--parallel",
            "--parallel-max",
            "12",
            "--resolve",
            resolve,
        ]
        for idx, path in enumerate(MUX_PATHS):
            body = out_dir / f"mux-{i}-{idx}.bin"
            cmd.extend(
                [
                    "-o",
                    str(body),
                    "-w",
                    "%{http_code} %{http_version} %{time_total}\\n",
                    "-H",
                    f"Cookie: auction_etl_session={cookie}",
                    base + path,
                ]
            )
        started = time.perf_counter()
        proc = subprocess.run(cmd, check=False, capture_output=True, text=True)
        wall_ms = (time.perf_counter() - started) * 1000.0
        walls.append(wall_ms)
        lines = [line for line in (proc.stdout or "").splitlines() if line.strip()]
        if proc.returncode != 0 or len(lines) != len(MUX_PATHS):
            fails += 1
            continue
        for line in lines:
            parts = line.split(" ")
            status = parts[0] if parts else ""
            version = parts[1] if len(parts) > 1 else ""
            versions.add(version)
            if status != "200" or version != expect_version:
                fails += 1
    return {
        "repeats": repeats,
        "paths": list(MUX_PATHS),
        "fails": fails,
        "versions": sorted(versions),
        "wall_ms": dist_ms(walls),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default="https://localhost:8501")
    parser.add_argument("--resolve", default="localhost:8501:127.0.0.1")
    parser.add_argument("--cookie-file", default="/tmp/auction-loadtest/session.cookie")
    parser.add_argument("--out", default="/tmp/auction-transport-bench/result.json")
    parser.add_argument("--warmup", type=int, default=2)
    parser.add_argument("--samples", type=int, default=21)
    parser.add_argument("--mux-repeats", type=int, default=11)
    parser.add_argument("--http2-only", action="store_true")
    parser.add_argument("--listing-marketplace", default="yahoo_fleamarket")
    parser.add_argument("--listing-id", default="1183413042")
    args = parser.parse_args()

    cookie = Path(args.cookie_file).read_text(encoding="utf-8").strip()
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    body_path = out_path.parent / "body.bin"
    protocols = (("http2", "--http2", "2"),) if args.http2_only else PROTOCOLS
    routes = build_routes(args.listing_marketplace, args.listing_id)

    started = datetime.now(timezone.utc).isoformat()
    samples = run_sequential(
        base=args.base,
        resolve=args.resolve,
        cookie=cookie,
        routes=routes,
        protocols=protocols,
        warmup=args.warmup,
        samples=args.samples,
        body_path=body_path,
    )
    mux = {}
    if not args.http2_only:
        for name, flag, ver in PROTOCOLS:
            mux[name] = run_mux(
                base=args.base,
                resolve=args.resolve,
                cookie=cookie,
                proto_flag=flag,
                expect_version=ver,
                repeats=args.mux_repeats,
                out_dir=out_path.parent,
            )
    else:
        mux["http2"] = run_mux(
            base=args.base,
            resolve=args.resolve,
            cookie=cookie,
            proto_flag="--http2",
            expect_version="2",
            repeats=args.mux_repeats,
            out_dir=out_path.parent,
        )

    summary = summarize(samples)
    payload = {
        "generated_at": started,
        "finished_at": datetime.now(timezone.utc).isoformat(),
        "base": args.base,
        "account": "loadtest@example.invalid",
        "account_id": "ab787df9-8089-5b2e-8454-989c56a46a87",
        "warmup": args.warmup,
        "samples_per_route_protocol": args.samples,
        "percentile_rule": "nearest-rank, no interpolation, p100 = max",
        "route_count": len(routes),
        "protocols": [name for name, _flag, _ver in protocols],
        "summary": summary,
        "mux": mux,
        "samples": samples,
    }
    out_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(
        json.dumps(
            {
                "out": str(out_path),
                "n": summary["n"],
                "fails": summary["fails"],
                "mixed": summary["mixed"],
                "mux": {key: value["wall_ms"] for key, value in mux.items()},
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
