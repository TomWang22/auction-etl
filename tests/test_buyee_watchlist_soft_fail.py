"""Buyee watchlist failures must not abort later marketplaces."""

from __future__ import annotations

from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
RUNNER = ROOT / "scripts" / "run_latest_auction_refresh.py"


def test_authenticated_buyee_watchlist_crawl_is_soft_failed() -> None:
    """Empty/WAF Buyee watchlist degrades Buyee and continues the refresh."""

    source = RUNNER.read_text(encoding="utf-8")
    phase = 'phase="Crawl authenticated Buyee closed watchlist"'
    assert phase in source

    block_start = source.index(phase)
    soft_fail_at = source.index("BUYEE_WATCHLIST_UNAVAILABLE", block_start)
    # Include HTTPS crawl, owner fallback, and soft-fail emit.
    window = source[block_start - 800 : soft_fail_at + 1200]
    assert "allow_failure=True" in window
    assert "BUYEE_WATCHLIST_UNAVAILABLE" in window
    assert "zero auction links" in window
    assert "continuing with remaining marketplaces" in window
    assert '"unavailable"' in window
    assert '"degraded"' not in window
    assert 'raise RuntimeError(\n\n                        "Buyee returned zero fetched pages."' not in source
