"""eBay headed purchase-history ingest helpers (no live browser)."""

from __future__ import annotations

from decimal import Decimal

from auction_etl.services.collection_import import ParseResult, ParsedPurchase
from auction_etl.services.purchase_ingest_ebay import (
    filter_dismissed_ebay_purchases,
    ingest_ebay_purchase_pages,
)
from auction_etl.services.purchase_ingest_state import PurchaseIngestState


def test_filter_dismissed_ebay_orders() -> None:
    parsed = ParseResult(
        source="ebay",
        purchases=(
            ParsedPurchase(
                source="ebay",
                external_id="111",
                title="Keep",
                seller="a",
                paid_amount=Decimal("10"),
                paid_currency="USD",
                paid_on=None,
                catalog_number=None,
                order_id="ORD-KEEP",
            ),
            ParsedPurchase(
                source="ebay",
                external_id="222",
                title="Skip",
                seller="b",
                paid_amount=Decimal("20"),
                paid_currency="USD",
                paid_on=None,
                catalog_number=None,
                order_id="ORD-SKIP",
            ),
        ),
        note="",
    )
    state = PurchaseIngestState(dismissed_ebay_order_ids={"ORD-SKIP"})
    filtered, skipped = filter_dismissed_ebay_purchases(parsed, state)
    assert [row.external_id for row in filtered.purchases] == ["111"]
    assert skipped == ("ORD-SKIP",)


def test_ingest_ebay_purchase_pages_uses_parser(monkeypatch) -> None:
    def fake_parse(pages):
        assert pages == ["page-one"]
        return ParseResult(source="ebay", purchases=(), note="ok")

    monkeypatch.setattr(
        "auction_etl.services.purchase_ingest_ebay.parse_purchase_pages",
        fake_parse,
    )
    result = ingest_ebay_purchase_pages(["page-one"], PurchaseIngestState())
    assert result.pages_fetched == 1
    assert "pages=1" in result.note
