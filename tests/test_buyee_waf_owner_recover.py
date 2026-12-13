"""Buyee HTTPS WAF blocks must recover via the headed owner before giving up."""

from __future__ import annotations

from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
RUNNER = ROOT / "scripts" / "run_latest_auction_refresh.py"


def test_access_blocked_https_preflight_recovers_via_owner_verify() -> None:
    """Expired aws-waf-token must not leave Buyee unavailable without owner retry."""

    source = RUNNER.read_text(encoding="utf-8")
    marker = "BUYEE_ACCESS_BLOCKED_EXIT_CODE"
    assert marker in source

    # Recovery must run before buyee_available is finalized from auth_status.
    https_phase = 'phase="Verify reusable Buyee HTTPS authentication"'
    available_assign = "buyee_available = auth_status == 0"
    https_at = source.index(https_phase)
    available_at = source.index(available_assign, https_at)
    window = source[https_at:available_at]

    assert "BUYEE_ACCESS_BLOCKED_EXIT_CODE" in window
    assert '"scripts/run_buyee_owner_job.py"' in window
    assert '"verify_closed_watchlist"' in window
    assert '"--skip-http-preflight"' in window
    assert '"--socket-path"' in window
    assert "buyee-waf-recover" in window or "buyee_waf_recover" in window
    assert "Reconnect Buyee signed-in session" in window
    assert "BUYEE_SESSION_RECONNECT" in window
    assert "Sign in to Buyee" in window


def test_watchlist_https_failure_falls_back_to_owner_crawl() -> None:
    """Closed-watchlist HTTPS zero-links/WAF must try owner crawl before soft-fail."""

    source = RUNNER.read_text(encoding="utf-8")
    phase = 'phase="Crawl authenticated Buyee closed watchlist"'
    assert phase in source
    start = source.index(phase)
    # Soft-fail / unavailable emit follows the crawl block.
    end = source.index('BUYEE_WATCHLIST_UNAVAILABLE', start)
    window = source[start - 400 : end]

    assert '"scripts/run_buyee_owner_job.py"' in window
    assert '"crawl_closed_watchlist"' in window
    assert '"crawl"' in window
    assert '"url"' in window
    assert "BUYEE_URL" in window or "watchlist/closed" in window
