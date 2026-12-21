"""Nearest-rank transport benchmark helpers."""

from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "run_transport_benchmark",
    ROOT / "scripts" / "run_transport_benchmark.py",
)
assert SPEC is not None and SPEC.loader is not None
MOD = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MOD)


def test_nearest_rank_uses_ceil_and_p100_is_max() -> None:
    values = [float(i) for i in range(1, 22)]

    assert MOD.nearest_rank(values, 50) == 11.0
    assert MOD.nearest_rank(values, 99) == 21.0
    assert MOD.nearest_rank(values, 99.9) == 21.0
    assert MOD.nearest_rank(values, 100) == 21.0


def test_summarize_keeps_unauth_and_session_me_apart() -> None:
    samples = []
    for expect, surface, status, nbytes in (
        ("401", "unauth", "401", 37),
        ("200", "api", "200", 203),
    ):
        for proto, version in (("http1", "1.1"), ("http2", "2"), ("http3", "3")):
            samples.append(
                {
                    "path": "/api/auth/me",
                    "expect": expect,
                    "surface": surface,
                    "protocol": proto,
                    "expect_version": version,
                    "exit": 0,
                    "status": status,
                    "version": version,
                    "bytes": nbytes,
                    "time_ms": 8.0,
                }
            )

    summary = MOD.summarize(samples)
    routes = summary["routes"]

    assert summary["fails"] == 0
    assert len(routes) == 2
    assert routes[0]["expect"] == "401"
    assert routes[0]["bytes"] == 37
    assert routes[0]["http2"]["n"] == 1
    assert routes[1]["expect"] == "200"
    assert routes[1]["bytes"] == 203
