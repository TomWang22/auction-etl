"""Durable pending purchase queue for headed ingest."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path

from auction_etl.services.collection_import import ParsedPurchase
from auction_etl.services.purchase_ingest_buyee import buyee_shipped_list_url
from auction_etl.services import purchase_ingest_queue as queue


def test_buyee_shipped_list_url_uses_page_query() -> None:
    assert buyee_shipped_list_url(1).endswith("page=1&lang=default")
    assert "/shipped/1?" in buyee_shipped_list_url(2)
    assert "page=2" in buyee_shipped_list_url(2)


def test_pending_queue_round_trip(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("AUCTION_PURCHASE_PENDING_DIR", str(tmp_path))
    purchase = ParsedPurchase(
        source="buyee",
        external_id="m1",
        title="Test LP",
        seller="JDirectItems",
        paid_amount=Decimal("1000"),
        paid_currency="JPY",
        paid_on=date(2026, 10, 1),
        catalog_number="ABC-1",
        billing_note="Shipping 500 JPY",
        order_id="R1",
        delivered_on=date(2026, 10, 5),
    )
    path = queue.save_pending_purchases("acct-1", [purchase], note="smoke")
    assert path.is_file()
    loaded = queue.load_pending_purchases("acct-1")
    assert len(loaded) == 1
    assert loaded[0].external_id == "m1"
    assert loaded[0].paid_amount == Decimal("1000")
    assert loaded[0].paid_on == date(2026, 10, 1)
    assert loaded[0].delivered_on == date(2026, 10, 5)
    queue.clear_pending_purchases("acct-1")
    assert queue.load_pending_purchases("acct-1") == []
