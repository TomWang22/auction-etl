"""Collection spend buckets: eBay sales tax vs Buyee domestic/intl/fees/customs."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

from auction_etl.services.collection_spend import (
    copy_cost_breakdown,
    enrich_spend_rows,
    marketplace_cost_rollups,
)
from auction_etl.services.collection_shelf import (
    _row_catalog,
    unmatched_identity_rows,
)

SPEND_VIEW = Path("app/collection_spend_view.py")
COLLECTION_PAGE = Path("app/pages/17_My_Collection.py")


def test_ebay_breakdown_keeps_sales_tax_not_buyee_intl() -> None:
    row = {
        "marketplace": "ebay",
        "paid_amount": Decimal("157"),
        "paid_currency": "USD",
        "shipping_amount": Decimal("7.77"),
        "tax_amount": Decimal("9.81"),
        "fee_amount": None,
        "billing_note": "Shipping 7.77 USD\nTax 9.81 USD\nOrder total 174.58 USD",
        "package_item": Decimal("157"),
        "package_shipping": Decimal("7.77"),
        "package_tax": Decimal("9.81"),
    }
    parts = copy_cost_breakdown(row)
    assert parts["item"] == Decimal("157")
    assert parts["shipping"] == Decimal("7.77")
    assert parts["shipping_domestic"] == Decimal("0")
    assert parts["shipping_international"] == Decimal("0")
    assert parts["tax"] == Decimal("9.81")
    assert parts["tax_sales"] == Decimal("9.81")
    assert parts["tax_customs"] == Decimal("0")
    assert parts["fees"] == Decimal("0")
    assert parts["total"] == Decimal("174.58")


def test_buyee_breakdown_splits_shipping_and_proxy_fees() -> None:
    note = (
        "Domestic shipping 880\n"
        "Plan fee 300\n"
        "Service fee 200\n"
        "Customs clearance 100\n"
    )
    row = {
        "marketplace": "buyee",
        "paid_amount": Decimal("440"),
        "paid_currency": "JPY",
        "billing_note": note,
        "package_item": Decimal("1441"),
        "package_shipping": Decimal("10176"),
        "package_tax": Decimal("1105"),
    }
    parts = copy_cost_breakdown(row)
    assert parts["shipping_domestic"] == Decimal("880")
    assert parts["shipping_international"] == Decimal("3107")
    assert parts["shipping"] == Decimal("880") + Decimal("3107")
    assert parts["tax_customs"] == Decimal("337")
    assert parts["tax"] == Decimal("337")
    assert parts["fee_plan"] == Decimal("300")
    assert parts["fee_service"] == Decimal("200")
    assert parts["fee_clearance"] == Decimal("100")
    assert parts["fees"] == Decimal("600")
    assert parts["total"] == (
        Decimal("440")
        + parts["shipping"]
        + parts["tax"]
        + parts["fees"]
    )


def test_rollup_parts_sum_to_landed() -> None:
    enriched = enrich_spend_rows(
        [
            {
                "marketplace": "ebay",
                "paid_amount": Decimal("100"),
                "paid_currency": "USD",
                "shipping_amount": Decimal("10"),
                "tax_amount": Decimal("6.25"),
                "billing_note": "",
            },
            {
                "marketplace": "buyee",
                "paid_amount": Decimal("440"),
                "paid_currency": "JPY",
                "billing_note": (
                    "Domestic shipping 880\nPlan fee 300\n"
                    "USD rate 0.0067 for 1 JPY"
                ),
                "package_item": Decimal("440"),
                "package_shipping": Decimal("5000"),
                "package_tax": Decimal("500"),
            },
        ]
    )
    rollup = marketplace_cost_rollups(enriched)
    parts = sum(
        Decimal(str(rollup[key]))
        for key in ("item_usd", "shipping_usd", "tax_usd", "fees_usd")
    )
    assert abs(parts - Decimal(str(rollup["landed_usd"]))) < Decimal("0.02")


def test_row_catalog_reads_title_when_field_blank() -> None:
    assert _row_catalog(
        {
            "catalog_number": None,
            "listing_title": "帯国内盤山口百恵/メビウスゲーム/CBS/SONY 25AH974 LP",
        }
    ) == "25AH-974"


def test_row_catalog_reads_labeled_description_and_known_album() -> None:
    assert _row_catalog(
        {
            "catalog_number": None,
            "listing_title": "Teresa Teng LP",
            "description": "Condition Details\nCatalog number PCS 7088\n/ Jacket: EX-",
        }
    ) == "PCS-7088"
    assert _row_catalog(
        {
            "catalog_number": "CBS/SONY",
            "listing_title": (
                "RARE EX/EX ORIG 1st Hong Kong 1983 TERESA TENG "
                "鄧麗君 漫步人生路 LP VINYL Pop Folk"
            ),
            "artist_name": "Teresa Teng",
            "media_type": "LP",
        }
    ) == "SOLL-170"
    assert _row_catalog(
        {
            "catalog_number": None,
            "listing_title": "Momoe Yamaguchi - Mizuuminokesshin",
            "description": "○品番TACL-2400\n《コンディション》",
        }
    ) == "TACL-2400"


def test_unmatched_identity_rows_skips_matched_and_bulk() -> None:
    leftovers = unmatched_identity_rows(
        [
            {
                "marketplace": "buyee",
                "listing_id": "a1",
                "pressing_id": 1,
                "title": "Matched",
            },
            {
                "marketplace": "buyee",
                "listing_id": "b2",
                "pressing_id": None,
                "title": "Need Discogs 25AH-662",
                "catalog_number": None,
            },
            {
                "marketplace": "buyee",
                "listing_id": "lot",
                "pressing_id": None,
                "manual_media_type": "LP_BULK_LOT",
                "title": "Bulk",
            },
        ]
    )
    assert len(leftovers) == 1
    assert leftovers[0]["listing_id"] == "b2"
    assert leftovers[0]["catalog"] == "25AH-662"


def test_spend_view_has_line_charts_platform_filter_and_expense_table() -> None:
    """HCI: Spend is a My collection view; line charts + platform filter."""

    source = SPEND_VIEW.read_text(encoding="utf-8")
    assert '("Week", "Month", "Year")' in source
    assert 'PLATFORM_ALL = "All platforms"' in source
    assert '"eBay", "Buyee", "Record City"' in source
    assert "mark_line" in source
    assert "mark_area" not in source
    assert "Expense table" in source
    assert "spending_over_time" in source
    assert "cached_spend_rows" in source
    assert 'show_spinner="Loading spend…"' in source
    collection = COLLECTION_PAGE.read_text(encoding="utf-8")
    assert '("Shelf", "Acquisition", "Spend")' in collection
    assert "render_collection_spend" in collection
    assert 'key="collection-main-view"' in collection
    # Bring-in chrome belongs on Acquisition, not above every view.
    main = collection.split("def main()", 1)[1]
    shelf_branch = main.split('if view == "Shelf":', 1)[1].split(
        'if view == "Acquisition":', 1
    )[0]
    assert "_render_import" not in shelf_branch
    assert "Bring in purchases" not in shelf_branch
