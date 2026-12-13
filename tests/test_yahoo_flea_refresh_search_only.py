"""Yahoo フリマ refresh must stay search-only (no sticky detail 429 loops)."""

from __future__ import annotations

import inspect
from pathlib import Path

from auction_etl.services import yahoo_jp_ingest


ROOT = Path(__file__).resolve().parents[1]


def test_refresh_skips_fleamarket_detail_seller_enrich() -> None:
    """PayPay flea item URLs rate-limit hard; refresh must not detail-enrich them."""

    source = inspect.getsource(
        yahoo_jp_ingest.refresh_yahoo_marketplace_for_account
    )

    assert "enrich_opaque_yahoo_sellers" in source
    assert "yahoo_fleamarket" in source
    # Flea branch must skip detail enrich; auction may still enrich.
    assert "seller_enrich_skipped" in source or "skip_seller_enrich" in source
    assert 'marketplace == "yahoo_fleamarket"' in source


def test_flea_seller_enrich_stops_after_few_rate_limits() -> None:
    """If flea detail enrich ever runs, bail after a short 429 streak."""

    source = inspect.getsource(
        yahoo_jp_ingest._enrich_yahoo_seller_rows
    )
    assert "consecutive_rate_limits" in source
    # Prefer a tight stop for flea sticky limits (not the old 8-deep 80s ladder).
    assert (
        "FLEA_SELLER_ENRICH_RATE_LIMIT_STOP" in source
        or "marketplace == \"yahoo_fleamarket\"" in source
    )


def test_tracked_hash_uses_committed_tip_not_dirty_worktree() -> None:
    """Dirty local edits must not change the guarded source fingerprint."""

    round_source = (
        ROOT / "scripts" / "run_multisource_ingestion_round.py"
    ).read_text(encoding="utf-8")
    start = round_source.index("def git_tracked_hash")
    end = round_source.index("\ndef ", start + 1)
    window = round_source[start:end]

    assert 'git"' in window or "git'," in window
    assert "rev-parse" in window
    assert "HEAD" in window
    # Must not fingerprint the dirty worktree via git diff HEAD.
    assert '"diff"' not in window
    assert "'diff'" not in window
