"""Buyee package ingest orchestration (no live browser)."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from auction_etl.services.collection_import import ParseResult, ParsedPurchase
from auction_etl.services.purchase_ingest_buyee import (
    BuyeeSignInError,
    buyee_html_needs_signin,
    buyee_page_looks_authenticated,
    buyee_url_needs_signin,
    ingest_buyee_packages_from_html_and_pdfs,
    select_packages_for_ingest,
    wait_for_buyee_package_sign_in,
)
from auction_etl.services.purchase_ingest_discovery import parse_buyee_mybaggages_html
from auction_etl.services.purchase_ingest_state import (
    PurchaseIngestState,
    dismiss_package,
)

FIXTURE = (
    Path(__file__).resolve().parent / "fixtures" / "buyee_mybaggages_sample.html"
)


def test_select_packages_skips_dismissed_and_already_ingested() -> None:
    packages = parse_buyee_mybaggages_html(FIXTURE.read_text(encoding="utf-8"))
    state = PurchaseIngestState(
        ingested_package_ids={"K2610013336"},
    )
    state = dismiss_package(state, "K2605299391")
    selected = select_packages_for_ingest(packages, state)
    assert selected == ()
    forced = select_packages_for_ingest(packages, state, force=True)
    assert [pkg.package_id for pkg in forced] == ["K2610013336"]


def test_ingest_from_html_uses_pdf_fetcher(monkeypatch) -> None:
    html = FIXTURE.read_text(encoding="utf-8")
    fetched: list[str] = []

    def fake_parse_pages(pages):
        assert pages
        return ParseResult(
            source="buyee",
            purchases=(
                ParsedPurchase(
                    source="buyee",
                    external_id="m111",
                    title="Test",
                    seller="JDirectItems",
                    paid_amount=None,
                    paid_currency="JPY",
                    paid_on=None,
                    catalog_number=None,
                ),
            ),
            note="",
        )

    monkeypatch.setattr(
        "auction_etl.services.purchase_ingest_buyee.extract_pdf_text",
        lambda data: "JDirectItems Auction(m111)\nItem Price 100",
    )
    monkeypatch.setattr(
        "auction_etl.services.purchase_ingest_buyee.parse_purchase_pages",
        fake_parse_pages,
    )

    def fetcher(package):
        fetched.append(package.package_id)
        return b"%PDF-fake"

    result = ingest_buyee_packages_from_html_and_pdfs(
        mybaggages_html=html,
        pdf_fetcher=fetcher,
        state=PurchaseIngestState(),
    )
    assert fetched == ["K2610013336", "K2605299391"]
    assert len(result.parsed.purchases) == 1
    assert "fetched=2" in result.note
    assert "K2699999999" in result.packages_skipped_not_billable


def test_buyee_url_needs_signin() -> None:
    assert buyee_url_needs_signin("https://buyee.jp/signup/login?lang=en")
    assert buyee_url_needs_signin("https://buyee.jp/signin")
    assert buyee_url_needs_signin("https://buyee.jp/signup/twofactor")
    assert not buyee_url_needs_signin(
        "https://buyee.jp/mybaggages/shipped/1?term=0&page=1"
    )
    assert not buyee_url_needs_signin("")


def test_buyee_html_needs_signin_login_title_and_empty_shell() -> None:
    delivery = (
        "https://buyee.jp/mybaggages/shipped/1?term=0&page=1&lang=default"
    )
    assert buyee_html_needs_signin(
        "<html><head><title>Login /【Buyee】</title></head></html>",
        delivery,
    )
    assert buyee_html_needs_signin(
        "<!DOCTYPE html><html><head><title>Package Information</title></head></html>",
        delivery,
    )
    fixture = FIXTURE.read_text(encoding="utf-8")
    assert not buyee_html_needs_signin(fixture, delivery)
    assert buyee_page_looks_authenticated(delivery, fixture)


def test_wait_for_buyee_package_sign_in_does_not_reload() -> None:
    calls = {"wait": 0}

    class FakePage:
        url = "https://buyee.jp/signup/login"

        def content(self) -> str:
            if calls["wait"] >= 1:
                self.url = (
                    "https://buyee.jp/mybaggages/shipped/1?term=0&page=1"
                )
                return FIXTURE.read_text(encoding="utf-8")
            return "<title>Login /【Buyee】</title>"

        def wait_for_timeout(self, _ms: int) -> None:
            calls["wait"] += 1

        def goto(self, *_a, **_k) -> None:
            raise AssertionError("must not reload mid sign-in")

    page = FakePage()
    assert wait_for_buyee_package_sign_in(page, timeout_seconds=30) is True
    assert calls["wait"] >= 1


def test_wait_for_buyee_package_sign_in_times_out() -> None:
    page = SimpleNamespace(
        url="https://buyee.jp/signup/login",
        content=lambda: "<title>Login</title>",
        wait_for_timeout=lambda _ms: None,
    )
    with pytest.raises(BuyeeSignInError):
        wait_for_buyee_package_sign_in(page, timeout_seconds=0)
