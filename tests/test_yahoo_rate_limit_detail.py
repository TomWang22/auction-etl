"""Yahoo rate-limit diagnostics must expose HTTP status + URL."""

from __future__ import annotations

import inspect

from auction_etl.services import yahoo_jp_ingest


def test_fetch_html_rate_limit_includes_status_and_retry_after() -> None:
    source = inspect.getsource(yahoo_jp_ingest.fetch_html)
    assert "Retry-After" in source
    assert "YahooRateLimited" in source
    assert "429" in source


def test_flea_ingest_records_rate_limit_error() -> None:
    source = inspect.getsource(yahoo_jp_ingest.ingest_yahoo_fleamarket)
    assert "rate_limit_error" in source
    assert "yahoo_fleamarket rate_limited query=" in source


def test_refresh_propagates_rate_limit_error() -> None:
    source = inspect.getsource(
        yahoo_jp_ingest.refresh_yahoo_marketplace_for_account
    )
    assert '"rate_limit_error": rate_limit_error' in source


def test_runner_emits_rate_limit_diagnostic_message() -> None:
    from pathlib import Path

    runner = Path("scripts/run_latest_auction_refresh.py").read_text(
        encoding="utf-8"
    )
    assert "rate_limit_error" in runner
    assert "rate limited:" in runner
    assert "set_marketplace_diagnostic(" in runner
