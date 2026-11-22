"""eBay headed purchase-history ingest helpers (no live browser)."""

from __future__ import annotations

from decimal import Decimal

from auction_etl.services.collection_import import ParseResult, ParsedPurchase
from auction_etl.services.purchase_ingest_ebay import (
    discover_ebay_order_detail_urls,
    ebay_url_needs_signin,
    filter_dismissed_ebay_purchases,
    ingest_ebay_purchase_pages,
    normalize_ebay_order_detail_url,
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
    calls: list[list[str]] = []

    def fake_parse(pages):
        calls.append(list(pages))
        if pages == ["detail-one"]:
            return ParseResult(
                source="ebay",
                purchases=(
                    ParsedPurchase(
                        source="ebay",
                        external_id="111",
                        title="From detail",
                        seller="a",
                        paid_amount=Decimal("10"),
                        paid_currency="USD",
                        paid_on=None,
                        catalog_number=None,
                        order_id="ORD-1",
                        billing_note="Shipping 2 USD\nTax 1 USD\nOrder total 13 USD",
                    ),
                ),
                note="detail",
            )
        return ParseResult(
            source="ebay",
            purchases=(
                ParsedPurchase(
                    source="ebay",
                    external_id="111",
                    title="From history",
                    seller="a",
                    paid_amount=Decimal("10"),
                    paid_currency="USD",
                    paid_on=None,
                    catalog_number=None,
                    order_id="ORD-1",
                ),
                ParsedPurchase(
                    source="ebay",
                    external_id="222",
                    title="History only",
                    seller="b",
                    paid_amount=Decimal("20"),
                    paid_currency="USD",
                    paid_on=None,
                    catalog_number=None,
                    order_id="ORD-2",
                ),
            ),
            note="history",
        )

    monkeypatch.setattr(
        "auction_etl.services.purchase_ingest_ebay.parse_purchase_pages",
        fake_parse,
    )
    result = ingest_ebay_purchase_pages(
        ["page-one"],
        PurchaseIngestState(),
        detail_pages=["detail-one"],
    )
    assert calls[0] == ["detail-one"]
    assert result.pages_fetched == 1
    assert result.detail_pages_fetched == 1
    assert [row.external_id for row in result.parsed.purchases] == ["111", "222"]
    assert "Shipping 2 USD" in (result.parsed.purchases[0].billing_note or "")
    assert "pages=1" in result.note
    assert "details=1" in result.note


def test_discover_ebay_order_detail_urls_from_history_markup() -> None:
    html = """
    <a href="/vod/FetchOrderDetails?itemId=1&transactionId=2">View order details</a>
    <a href="https://www.ebay.com/mesh/ord/details?orderId=ABC-1">View order details</a>
    <a href="https://example.com/vod/FetchOrderDetails?x=1">View order details</a>
    """
    urls = discover_ebay_order_detail_urls(html)
    assert urls == (
        "https://www.ebay.com/vod/FetchOrderDetails?itemId=1&transactionId=2",
        "https://www.ebay.com/mesh/ord/details?orderId=ABC-1",
    )
    assert normalize_ebay_order_detail_url("/help") is None
    assert (
        normalize_ebay_order_detail_url(
            "https://order.ebay.com/ord/show?orderId=21-15152-88132&amp;purchaseOrderId=21-1515-288131"
        )
        == "https://order.ebay.com/ord/show?orderId=21-15152-88132&purchaseOrderId=21-1515-288131"
    )


def test_ebay_url_needs_signin() -> None:
    assert ebay_url_needs_signin("https://signin.ebay.com/ws/eBayISAPI.dll")
    assert ebay_url_needs_signin("https://www.ebay.com/signin/s")
    assert not ebay_url_needs_signin("https://www.ebay.com/mye/myebay/purchase")
    assert not ebay_url_needs_signin("")
