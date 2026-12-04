"""eBay headed purchase-history ingest helpers (no live browser)."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

from auction_etl.services.collection_import import ParseResult, ParsedPurchase
from auction_etl.services.purchase_ingest_ebay import (
    discover_ebay_order_detail_urls,
    ebay_purchase_chrome_args,
    ebay_url_needs_signin,
    filter_dismissed_ebay_purchases,
    ingest_ebay_purchase_pages,
    normalize_ebay_order_detail_url,
    open_ebay_password_signin,
    page_looks_like_passkey_signin,
    wait_for_ebay_purchase_sign_in,
)
from auction_etl.services.purchase_ingest_state import PurchaseIngestState


def test_headed_purchase_ingest_prefers_live_ebay_cdp() -> None:
    source = Path(
        "auction_etl/services/purchase_ingest_ebay.py"
    ).read_text(encoding="utf-8")

    assert "cdp_url = ebay_cdp_url()" in source
    assert "connect_ebay_cdp_context(playwright, cdp_url)" in source
    assert "borrowed_browser = browser" in source
    assert "ebay_storage_state_health(state_file)" in source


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
                    external_id="999",
                    title=(
                        "Teresa Teng 邓丽君 Black Vinyl LP Record "
                        "10亿个掌声 Exclusive Limited Edition 12in Gift"
                    ),
                    seller="",
                    paid_amount=Decimal("51.81"),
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


def test_ebay_purchase_chrome_args_force_visible_and_disable_webauthn() -> None:
    args = ebay_purchase_chrome_args(
        (
            "--window-position=-2400,-200",
            "--window-size=1200,900",
            "--disable-features=Foo",
        )
    )
    assert "--window-position=80,80" in args
    assert "--window-position=-2400,-200" not in args
    feature_flags = [
        item for item in args if item.startswith("--disable-features=")
    ]
    assert len(feature_flags) == 1
    assert "WebAuthentication" in feature_flags[0]
    assert "Foo" in feature_flags[0]


class _FakeTextLocator:
    def __init__(self, *, count: int = 1) -> None:
        self._count = count
        self.clicked = False

    def count(self) -> int:
        return self._count

    @property
    def first(self) -> "_FakeTextLocator":
        return self

    def click(self, timeout: int = 0) -> None:
        del timeout
        self.clicked = True


class _FakeBodyLocator:
    def __init__(self, text: str) -> None:
        self._text = text

    def inner_text(self, timeout: int = 0) -> str:
        del timeout
        return self._text


class _FakeSignInPage:
    def __init__(self) -> None:
        self.url = "https://signin.ebay.com/ws/eBayISAPI.dll?SignIn"
        self.goto_calls: list[str] = []
        self.wait_calls = 0
        self._password = _FakeTextLocator(count=1)
        self._texts = {
            "Use password instead": self._password,
            "Need help signing in?": _FakeTextLocator(count=0),
            "Need help signing in": _FakeTextLocator(count=0),
            "More options": _FakeTextLocator(count=0),
            "Other options": _FakeTextLocator(count=0),
            "Switch accounts": _FakeTextLocator(count=0),
            "Switch account": _FakeTextLocator(count=0),
        }

    def locator(self, selector: str):
        assert selector == "body"
        return _FakeBodyLocator(
            "Welcome back!\nSign in with a passkey\nNeed help signing in?"
        )

    def get_by_text(self, label: str, exact: bool = False):
        del exact
        return self._texts.get(label, _FakeTextLocator(count=0))

    def wait_for_timeout(self, ms: int) -> None:
        del ms
        self.wait_calls += 1
        # After password click, pretend purchase history loaded.
        if self._password.clicked:
            self.url = "https://www.ebay.com/mye/myebay/purchase"

    def goto(self, url: str, **kwargs) -> None:
        del kwargs
        self.goto_calls.append(url)


def test_page_looks_like_passkey_signin() -> None:
    assert page_looks_like_passkey_signin(_FakeSignInPage())


def test_open_ebay_password_signin_clicks_password_fallback() -> None:
    page = _FakeSignInPage()
    assert open_ebay_password_signin(page) is True
    assert page._password.clicked is True


def test_wait_for_ebay_purchase_sign_in_does_not_reload(monkeypatch) -> None:
    page = _FakeSignInPage()
    monkeypatch.setattr(
        "auction_etl.services.purchase_ingest_ebay.time.time",
        lambda: 0,
    )
    # First loop sees sign-in; after password nudge + wait, URL is purchase.
    calls = {"n": 0}
    real_wait = page.wait_for_timeout

    def wait_once(ms: int) -> None:
        calls["n"] += 1
        real_wait(ms)
        if calls["n"] >= 1:
            # Advance clock past deadline next iteration if still stuck.
            pass

    page.wait_for_timeout = wait_once  # type: ignore[method-assign]
    assert wait_for_ebay_purchase_sign_in(page, timeout_seconds=30) is True
    assert page.goto_calls == []
    assert page._password.clicked is True
