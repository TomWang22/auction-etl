"""eBay headed purchase-history ingest helpers (no live browser)."""

from __future__ import annotations

import json
import os
from decimal import Decimal

import pytest

from auction_etl.browser.ebay_owner import EbayOwnerError
from auction_etl.services.collection_import import (
    ParseResult,
    ParsedPurchase,
    ebay_title_is_promo,
    ebay_title_needs_history_fallback,
)
from auction_etl.services.purchase_ingest_ebay import (
    discover_ebay_order_detail_urls,
    ebay_purchase_chrome_args,
    ebay_url_needs_signin,
    fetch_ebay_purchases_headed,
    filter_dismissed_ebay_purchases,
    ingest_ebay_purchase_pages,
    normalize_ebay_order_detail_url,
    open_ebay_password_signin,
    page_looks_like_passkey_signin,
    wait_for_ebay_purchase_sign_in,
)
from auction_etl.services.purchase_ingest_state import PurchaseIngestState


class _FakePurchasePage:
    def __init__(self) -> None:
        self.url = "https://www.ebay.com/mye/myebay/purchase"
        self.close_calls = 0

    def goto(self, url: str, **kwargs):
        del kwargs
        self.url = url
        return None

    def wait_for_timeout(self, ms: int) -> None:
        del ms

    def content(self) -> str:
        return "<html></html>"

    def close(self) -> None:
        self.close_calls += 1


class _FakePurchaseContext:
    def __init__(self, page: _FakePurchasePage) -> None:
        self.page = page
        self.close_calls = 0

    def new_page(self) -> _FakePurchasePage:
        return self.page

    def close(self) -> None:
        self.close_calls += 1


class _FakePurchaseBrowser:
    def __init__(self) -> None:
        self.close_calls = 0

    def close(self) -> None:
        self.close_calls += 1


class _FakePlaywrightSession:
    def __init__(self, playwright: object) -> None:
        self.playwright = playwright

    def __enter__(self) -> object:
        return self.playwright

    def __exit__(self, *args) -> None:
        del args


def test_headed_purchase_ingest_prefers_live_ebay_cdp(
    monkeypatch,
) -> None:
    page = _FakePurchasePage()
    context = _FakePurchaseContext(page)
    browser = _FakePurchaseBrowser()
    playwright = object()

    monkeypatch.setattr(
        "auction_etl.services.purchase_ingest_ebay.sync_playwright",
        lambda: _FakePlaywrightSession(playwright),
    )
    monkeypatch.setattr(
        "auction_etl.services.purchase_ingest_ebay.ebay_cdp_url",
        lambda: "http://127.0.0.1:9223",
    )

    def connect(candidate, endpoint_url):
        assert candidate is playwright
        assert endpoint_url == "http://127.0.0.1:9223"
        return browser, context

    monkeypatch.setattr(
        "auction_etl.services.purchase_ingest_ebay.connect_ebay_cdp_context",
        connect,
    )
    monkeypatch.setattr(
        "auction_etl.services.purchase_ingest_ebay.parse_purchase_pages",
        lambda pages: ParseResult(source="ebay", purchases=(), note=""),
    )

    result = fetch_ebay_purchases_headed(
        state=PurchaseIngestState(),
        max_pages=1,
        fetch_order_details=False,
    )

    assert result.pages_fetched == 1
    assert page.close_calls == 1
    assert context.close_calls == 0
    assert browser.close_calls == 0


class _FakeJarBrowser(_FakePurchaseBrowser):
    def __init__(self, context: _FakePurchaseContext) -> None:
        super().__init__()
        self.context = context
        self.storage_states: list[object] = []

    def new_context(self, *, storage_state=None) -> _FakePurchaseContext:
        self.storage_states.append(storage_state)
        return self.context


class _FakeJarChromium:
    def __init__(self, browser: _FakeJarBrowser) -> None:
        self.browser = browser
        self.launches: list[dict[str, object]] = []

    def launch(self, **options) -> _FakeJarBrowser:
        self.launches.append(options)
        return self.browser


class _FakeJarPlaywright:
    def __init__(self, chromium: _FakeJarChromium) -> None:
        self.chromium = chromium


def _write_jar(path, *, sensors: bool) -> None:
    names = ["nonsession", "ebay"]
    if sensors:
        names += ["_abck", "ak_bmsc", "bm_sz", "bm_sv"]
    path.write_text(
        json.dumps(
            {
                "cookies": [
                    {
                        "name": name,
                        "value": "v",
                        "domain": ".ebay.com",
                        "path": "/",
                        "expires": 9_999_999_999,
                    }
                    for name in names
                ],
                "origins": [],
            }
        ),
        encoding="utf-8",
    )


def _run_jar_fallback(monkeypatch, state_file):
    page = _FakePurchasePage()
    context = _FakePurchaseContext(page)
    browser = _FakeJarBrowser(context)
    chromium = _FakeJarChromium(browser)
    monkeypatch.setattr(
        "auction_etl.services.purchase_ingest_ebay.sync_playwright",
        lambda: _FakePlaywrightSession(_FakeJarPlaywright(chromium)),
    )
    monkeypatch.setattr(
        "auction_etl.services.purchase_ingest_ebay.ebay_cdp_url",
        lambda: None,
    )
    monkeypatch.setattr(
        "auction_etl.services.purchase_ingest_ebay.storage_state_path",
        lambda: state_file,
    )
    monkeypatch.setattr(
        "auction_etl.services.purchase_ingest_ebay.parse_purchase_pages",
        lambda pages: ParseResult(source="ebay", purchases=(), note=""),
    )
    result = fetch_ebay_purchases_headed(
        state=PurchaseIngestState(),
        max_pages=1,
        fetch_order_details=False,
    )
    return result, chromium, browser, context


@pytest.mark.parametrize("jar_kind", ("missing", "corrupt"))
def test_headed_purchase_ingest_opens_chrome_without_usable_jar(
    monkeypatch,
    tmp_path,
    capsys,
    jar_kind: str,
) -> None:
    state_file = tmp_path / "ebay-storage-state.json"
    if jar_kind == "corrupt":
        state_file.write_text("{not-json", encoding="utf-8")

    result, chromium, browser, context = _run_jar_fallback(
        monkeypatch,
        state_file,
    )

    assert result.pages_fetched == 1
    assert len(chromium.launches) == 1
    assert chromium.launches[0]["headless"] is False
    assert "--window-position=80,80" in chromium.launches[0]["args"]
    assert browser.storage_states == [None]
    assert context.close_calls == 1
    assert browser.close_calls == 1
    assert "EBAY_PURCHASE_JAR_WARNING" in capsys.readouterr().out


def test_headed_purchase_ingest_keeps_session_cookies_from_stale_jar(
    monkeypatch,
    tmp_path,
    capsys,
) -> None:
    state_file = tmp_path / "ebay-storage-state.json"
    _write_jar(state_file, sensors=True)
    os.utime(state_file, (1, 1))

    _, _, browser, _ = _run_jar_fallback(monkeypatch, state_file)

    (storage,) = browser.storage_states
    assert {cookie["name"] for cookie in storage["cookies"]} == {
        "nonsession",
        "ebay",
    }
    assert "reason=stale" in capsys.readouterr().out


def test_headed_purchase_ingest_uses_healthy_jar_as_is(
    monkeypatch,
    tmp_path,
    capsys,
) -> None:
    state_file = tmp_path / "ebay-storage-state.json"
    _write_jar(state_file, sensors=True)

    _, _, browser, _ = _run_jar_fallback(monkeypatch, state_file)

    (storage,) = browser.storage_states
    assert "_abck" in {cookie["name"] for cookie in storage["cookies"]}
    assert "EBAY_PURCHASE_JAR_WARNING" not in capsys.readouterr().out


class _FakeCdpSession:
    def __init__(self, calls: list[tuple[str, object]], *, fail: bool) -> None:
        self._calls = calls
        self._fail = fail

    def send(self, method: str, params=None):
        self._calls.append((method, params))
        if self._fail:
            raise RuntimeError("Browser domain unavailable")
        if method == "Browser.getWindowForTarget":
            return {
                "windowId": 7,
                "bounds": {
                    "left": -2400,
                    "top": -200,
                    "width": 1200,
                    "height": 900,
                    "windowState": "normal",
                },
            }
        return {}

    def detach(self) -> None:
        self._calls.append(("detach", None))


class _FakeSignInOwnerPage(_FakePurchasePage):
    def __init__(self) -> None:
        super().__init__()
        self.fronted = 0

    def goto(self, url: str, **kwargs):
        del kwargs
        self.url = "https://signin.ebay.com/ws/eBayISAPI.dll?SignIn"
        return None

    def bring_to_front(self) -> None:
        self.fronted += 1


class _FakeOwnerContext(_FakePurchaseContext):
    def __init__(self, page, *, fail: bool = False) -> None:
        super().__init__(page)
        self.cdp_calls: list[tuple[str, object]] = []
        self._fail = fail

    def new_cdp_session(self, page) -> _FakeCdpSession:
        assert page is self.page
        return _FakeCdpSession(self.cdp_calls, fail=self._fail)

    def storage_state(self, *, path: str) -> None:
        del path


def _run_cdp_signin(monkeypatch, tmp_path, context):
    waits: list[list[str]] = []

    def fake_wait(page, **kwargs):
        del kwargs
        waits.append([method for method, _ in context.cdp_calls])
        page.url = "https://www.ebay.com/mye/myebay/purchase"
        return True

    monkeypatch.setattr(
        "auction_etl.services.purchase_ingest_ebay.sync_playwright",
        lambda: _FakePlaywrightSession(object()),
    )
    monkeypatch.setattr(
        "auction_etl.services.purchase_ingest_ebay.ebay_cdp_url",
        lambda: "http://127.0.0.1:9223",
    )
    monkeypatch.setattr(
        "auction_etl.services.purchase_ingest_ebay.connect_ebay_cdp_context",
        lambda playwright, endpoint_url: (_FakePurchaseBrowser(), context),
    )
    monkeypatch.setattr(
        "auction_etl.services.purchase_ingest_ebay.storage_state_path",
        lambda: tmp_path / "ebay-storage-state.json",
    )
    monkeypatch.setattr(
        "auction_etl.services.purchase_ingest_ebay.wait_for_ebay_purchase_sign_in",
        fake_wait,
    )
    monkeypatch.setattr(
        "auction_etl.services.purchase_ingest_ebay.parse_purchase_pages",
        lambda pages: ParseResult(source="ebay", purchases=(), note=""),
    )
    return waits, fetch_ebay_purchases_headed(
        state=PurchaseIngestState(),
        max_pages=1,
        fetch_order_details=False,
    )


def test_cdp_purchase_signin_reveals_then_parks_owner_window(
    monkeypatch,
    tmp_path,
) -> None:
    page = _FakeSignInOwnerPage()
    context = _FakeOwnerContext(page)

    waits, result = _run_cdp_signin(monkeypatch, tmp_path, context)

    assert result.pages_fetched == 1
    assert page.fronted == 1
    assert waits == [
        ["Browser.getWindowForTarget", "Browser.setWindowBounds", "detach"]
    ]
    bounds_calls = [
        params
        for method, params in context.cdp_calls
        if method == "Browser.setWindowBounds"
    ]
    assert bounds_calls == [
        {"windowId": 7, "bounds": {"left": 80, "top": 80}},
        {
            "windowId": 7,
            "bounds": {
                "left": -2400,
                "top": -200,
                "width": 1200,
                "height": 900,
            },
        },
    ]
    assert context.close_calls == 0


def test_cdp_purchase_signin_fails_fast_when_owner_window_hidden(
    monkeypatch,
    tmp_path,
) -> None:
    page = _FakeSignInOwnerPage()
    context = _FakeOwnerContext(page, fail=True)

    with pytest.raises(EbayOwnerError, match="AUCTION_CHROME_VISIBLE=1"):
        _run_cdp_signin(monkeypatch, tmp_path, context)

    assert page.close_calls == 1
    assert context.close_calls == 0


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


def test_ebay_title_helpers_flag_promo_and_garbled_titles() -> None:
    promo = (
        "Teresa Teng 邓丽君 Black Vinyl LP Record "
        "10亿个掌声 Exclusive Limited Edition 12in Gift"
    )
    real = "Teresa Teng 鄧麗君 Polydor LP"

    assert ebay_title_is_promo(promo) is True
    assert ebay_title_is_promo(real) is False
    assert ebay_title_is_promo(None) is False
    assert ebay_title_needs_history_fallback(promo) is True
    assert ebay_title_needs_history_fallback("") is True
    assert ebay_title_needs_history_fallback("Ωж שׁ abc") is True
    assert ebay_title_needs_history_fallback(real) is False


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
