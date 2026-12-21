"""Match-queue query contracts: column projection, point lookup, account count."""

from __future__ import annotations

import os
import time
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text

from auction_etl.services.auction_intake import (
    list_queue_marketplaces,
    list_unassigned_auctions,
    queue_count,
)
from auction_etl.services.page_summaries import page_summary
from auction_etl.web_api.db import get_engine


SERVICE = Path("auction_etl/services/auction_intake.py")
MATCH_ROUTE = Path("auction_etl/web_api/routes/match.py")
PAGE_SUMMARIES = Path("auction_etl/services/page_summaries.py")
VIEW_MIGRATION = Path(
    "alembic/versions/f4a8c2d1e907_queue_view_auction_columns_up.sql"
)

DEFAULT_URL = (
    "postgresql+psycopg://auction:auction@"
    "127.0.0.1:5544/auction_warehouse"
)


def _engine():
    url = os.environ.get("DATABASE_URL", DEFAULT_URL)
    if url.startswith("postgresql://"):
        url = "postgresql+psycopg://" + url[len("postgresql://") :]
    return create_engine(url)


def _reachable() -> bool:
    try:
        with _engine().connect() as connection:
            connection.execute(text("SELECT 1"))
        return True
    except Exception:
        return False


def test_queue_view_reads_auction_columns() -> None:
    """Display fields come from warehouse.auction columns, not row JSON."""
    source = VIEW_MIGRATION.read_text(encoding="utf-8")

    assert "auction_record.title" in source
    assert "auction_record.catalog_number" in source
    assert "auction_record.auction_url" in source
    assert "auction_record.created_at" in source
    assert "->> 'auction_title'" not in source
    assert "->> 'updated_at'" not in source
    assert "auction_payload ->>" not in source


def test_queue_list_limits_before_payload() -> None:
    """The assignment queue pages first, then builds JSON for those rows."""
    source = SERVICE.read_text(encoding="utf-8")

    assert "warehouse.auction" in source
    assert "created_at DESC" in source
    assert "to_jsonb(" in source


def test_web_engine_disables_prepared_generic_plans() -> None:
    """Repeated match-list SQL must keep custom plans, not prepared generics."""
    source = Path("auction_etl/web_api/db.py").read_text(encoding="utf-8")

    assert "prepare_threshold" in source
    assert "None" in source


def test_match_detail_uses_point_lookup() -> None:
    """Queue detail loads one listing by marketplace and listing id."""
    source = MATCH_ROUTE.read_text(encoding="utf-8")
    finder = source.split("def _find_queue_row", 1)[1].split("def match_queue", 1)[0]

    assert "list_unassigned_auctions(" not in finder
    assert "get_unassigned_auction(" in finder


def test_match_page_summary_counts_visible_queue() -> None:
    """Nav match count uses the same account-visible queue as the Match page."""
    source = PAGE_SUMMARIES.read_text(encoding="utf-8")
    match_block = source.split('elif slug == "match":', 1)[1].split(
        'elif slug ==',
        1,
    )[0]

    assert "account_id" not in match_block or "queue_count(" in match_block
    assert "FROM system.new_auction_assignment_queue" not in match_block
    assert "queue_count(" in match_block


pytestmark_db = pytest.mark.skipif(
    not _reachable(),
    reason="local warehouse 5544 is not reachable",
)


@pytestmark_db
def test_live_queue_view_does_not_extract_display_fields_from_row_json() -> None:
    """The installed queue view projects real auction columns."""
    with _engine().connect() as connection:
        viewdef = connection.execute(
            text(
                "SELECT pg_get_viewdef("
                "'system.new_auction_assignment_queue'::regclass, true)"
            )
        ).scalar_one()

    assert "NULLIF(title," in viewdef
    assert "catalog_number" in viewdef
    assert "auction_url" in viewdef
    assert "created_at" in viewdef
    assert "->> 'auction_title'" not in viewdef
    assert "auction_payload ->>" not in viewdef


@pytestmark_db
def test_live_web_engine_prepare_threshold_is_disabled() -> None:
    """The Collector Review engine must not auto-prepare generic plans."""
    get_engine.cache_clear()
    engine = get_engine()
    with engine.connect() as connection:
        raw = connection.connection.dbapi_connection
        assert raw.prepare_threshold is None


@pytestmark_db
def test_live_queue_list_matches_view_and_stays_interactive() -> None:
    """Account-visible queue rows match the view and return well under 200 ms."""
    engine = _engine()
    with engine.connect() as connection:
        account_id = connection.execute(
            text(
                """
                SELECT account_id
                FROM account.auction_listing
                GROUP BY account_id
                ORDER BY count(*) DESC
                LIMIT 1
                """
            )
        ).scalar_one()

        view_rows = connection.execute(
            text(
                """
                SELECT
                    queue.marketplace,
                    queue.listing_id,
                    queue.display_title,
                    queue.catalog_hint,
                    queue.source_url,
                    queue.source_changed_at
                FROM system.new_auction_assignment_queue AS queue
                WHERE EXISTS (
                    SELECT 1
                    FROM account.auction_listing AS account_listing
                    WHERE account_listing.account_id = :account_id
                      AND account_listing.marketplace = queue.marketplace
                      AND account_listing.listing_id = queue.listing_id
                )
                ORDER BY
                    queue.source_changed_at DESC NULLS LAST,
                    queue.marketplace,
                    queue.listing_id
                LIMIT 200
                """
            ),
            {"account_id": str(account_id)},
        ).mappings().all()

    started = time.perf_counter()
    rows = list_unassigned_auctions(
        engine,
        account_id=account_id,
        limit=200,
    )
    elapsed_ms = (time.perf_counter() - started) * 1000

    assert elapsed_ms < 200
    assert len(rows) == len(view_rows)
    for row, view_row in zip(rows, view_rows, strict=True):
        assert row["marketplace"] == view_row["marketplace"]
        assert row["listing_id"] == view_row["listing_id"]
        assert row["display_title"] == view_row["display_title"]
        assert row["catalog_hint"] == view_row["catalog_hint"]
        assert row["source_url"] == view_row["source_url"]
        assert row["source_changed_at"] == view_row["source_changed_at"]
        assert "auction_payload" in row

    counted = queue_count(engine, account_id=account_id)
    assert counted >= len(rows)
    assert list_queue_marketplaces(engine, account_id=account_id)


@pytestmark_db
def test_live_match_page_summary_returns_queue_count() -> None:
    """Match nav summary reports the visible unassigned count."""
    engine = _engine()
    with engine.connect() as connection:
        account_id = str(
            connection.execute(
                text(
                    """
                    SELECT account_id
                    FROM account.auction_listing
                    GROUP BY account_id
                    ORDER BY count(*) DESC
                    LIMIT 1
                    """
                )
            ).scalar_one()
        )

    summary = page_summary(
        engine,
        account_id=account_id,
        slug="match",
    )
    assert summary is not None
    assert summary["stats"]["queue_rows"] == queue_count(
        engine,
        account_id=account_id,
    )
    assert summary["stats"]["queue_rows"] > 0
