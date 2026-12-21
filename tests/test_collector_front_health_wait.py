"""Collector front health wait names Hypercorn, then starts Caddy."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_collector_front_health_wait_mentions_hypercorn() -> None:
    source = (ROOT / "scripts" / "run_collector_front.sh").read_text(
        encoding="utf-8"
    )

    assert "Hypercorn exited before becoming healthy" in source
    assert "uvicorn exited" not in source
    assert "run_web_api.py" in source
    assert "run_caddy.sh" in source
