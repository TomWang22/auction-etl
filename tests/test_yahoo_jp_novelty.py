"""Unit tests for Yahoo JP novelty stop helpers."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from auction_etl.services.yahoo_jp_ingest import (
    UPSERT,
    page_is_all_older_or_equal,
    page_is_fully_known,
    row_params,
)


INGEST_SOURCE = (
    Path(__file__).resolve().parents[1]
    / "auction_etl"
    / "services"
    / "yahoo_jp_ingest.py"
)


def test_page_is_fully_known_requires_nonempty_subset() -> None:
    assert page_is_fully_known([], {"a"}) is False
    assert page_is_fully_known(["a", "b"], {"a", "b", "c"}) is True
    assert page_is_fully_known(["a", "x"], {"a", "b"}) is False


def test_page_is_all_older_or_equal_uses_watermark() -> None:
    watermark = datetime(2026, 11, 1, tzinfo=timezone.utc)
    older = [
        {"closing_at": "2026-10-31T12:00:00+00:00"},
        {"closing_at": "2026-11-01T00:00:00+00:00"},
    ]
    newer = [
        {"closing_at": "2026-11-02T00:00:00+00:00"},
        {"closing_at": "2026-10-01T00:00:00+00:00"},
    ]
    assert page_is_all_older_or_equal(older, watermark) is True
    assert page_is_all_older_or_equal(newer, watermark) is False
    assert page_is_all_older_or_equal(older, None) is False


def test_row_params_prefers_seller_name_over_opaque_id() -> None:
    named = row_params(
        {
            "marketplace": "yahoo_auction",
            "listing_id": "o1",
            "seller_id": "7ifvAro1a8ZZvvLyAccMyiRCGMcEq",
            "seller_name": "Face Records",
            "currency": "JPY",
        }
    )
    assert named["seller"] == "Face Records"

    opaque_only = row_params(
        {
            "marketplace": "yahoo_auction",
            "listing_id": "o2",
            "seller_id": "7ifvAro1a8ZZvvLyAccMyiRCGMcEq",
            "currency": "JPY",
        }
    )
    assert opaque_only["seller"] == "7ifvAro1a8ZZvvLyAccMyiRCGMcEq"


def test_yahoo_upsert_does_not_overwrite_human_seller_with_opaque_id() -> None:
    sql = str(UPSERT)
    assert "EXCLUDED.seller ~ '^[A-Za-z0-9]{16,}$'" in sql
    assert "EXCLUDED.seller ~ '^p[0-9]+$'" in sql
    assert "warehouse.auction.seller !~ '^[A-Za-z0-9]{16,}$'" in sql
    source = INGEST_SOURCE.read_text(encoding="utf-8")
    assert "backfill_yahoo_sellers_from_buyee" in source
    assert "backfill_buyee_sellers_from_yahoo" in source
    assert "enrich_opaque_yahoo_auction_sellers" in source
    assert "enrich_all_opaque_yahoo_auction_sellers" in source
    assert "enrich_all_opaque_yahoo_fleamarket_sellers" in source
    assert "clear_masked_yahoo_sellers" in source
    assert "seller_names_enriched" in source
    assert "requests.get" in source
    assert "YahooRateLimited" in source
    assert "stopped_early" in source
    assert "attempted_sellers" in source
    assert "_enrich_yahoo_seller_rows" in source
    assert "_opaque_yahoo_seller_rows" in source
    assert "enrich_opaque_yahoo_sellers" in source
