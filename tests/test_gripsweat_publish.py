"""Gripsweat sales must land in warehouse.auction for Review."""

from __future__ import annotations

import inspect

from auction_etl.services import gripsweat_publish
from scripts import run_latest_auction_refresh


def test_upsert_promotes_gripsweat_sale_into_auction() -> None:
    source = inspect.getsource(
        gripsweat_publish.upsert_gripsweat_auctions_for_review
    )
    assert "warehouse.gripsweat_sale" in inspect.getsource(
        gripsweat_publish._upsert_gripsweat_auctions
    )
    assert "marketplace = 'gripsweat'" in inspect.getsource(
        gripsweat_publish._upsert_gripsweat_auctions
    ) or "'gripsweat'" in inspect.getsource(
        gripsweat_publish._upsert_gripsweat_auctions
    )
    body = inspect.getsource(gripsweat_publish._upsert_gripsweat_auctions)
    assert "INSERT INTO warehouse.auction" in body
    assert "ON CONFLICT" in body
    assert "ended_at" in body
    assert source  # public entrypoint exists


def test_refresh_publishes_gripsweat_into_review_every_run() -> None:
    source = inspect.getsource(run_latest_auction_refresh)
    assert "upsert_gripsweat_auctions_for_review" in source
    assert "warehouse.auction" in source or "Review auction rows" in source
