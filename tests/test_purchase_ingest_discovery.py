"""Buyee mybaggages package discovery for headed purchase ingest."""

from __future__ import annotations

from pathlib import Path

from auction_etl.services.purchase_ingest_discovery import (
    buyee_pdfoutput_url,
    parse_buyee_mybaggages_html,
)

FIXTURE = (
    Path(__file__).resolve().parent / "fixtures" / "buyee_mybaggages_sample.html"
)


def test_buyee_pdfoutput_url_shape() -> None:
    assert (
        buyee_pdfoutput_url("K2605299391")
        == "https://buyee.jp/mybaggages/pdfoutput/K2605299391?lang=default"
    )


def test_parse_buyee_mybaggages_html_finds_billable_packages() -> None:
    html = FIXTURE.read_text(encoding="utf-8")
    packages = parse_buyee_mybaggages_html(html)
    by_id = {pkg.package_id: pkg for pkg in packages}

    assert set(by_id) == {"K2610013336", "K2605299391", "K2699999999"}

    multi = by_id["K2605299391"]
    assert multi.billable is True
    assert multi.item_count == 2
    assert multi.shipped_on is not None
    assert multi.tracking_number == "872423067220"
    assert multi.pdf_url == buyee_pdfoutput_url("K2605299391")

    waiting = by_id["K2699999999"]
    assert waiting.billable is False
    assert waiting.pdf_url == buyee_pdfoutput_url("K2699999999")


def test_billable_packages_helper_filters() -> None:
    html = FIXTURE.read_text(encoding="utf-8")
    from auction_etl.services.purchase_ingest_discovery import billable_buyee_packages

    billable = billable_buyee_packages(parse_buyee_mybaggages_html(html))
    assert [pkg.package_id for pkg in billable] == [
        "K2610013336",
        "K2605299391",
    ]
