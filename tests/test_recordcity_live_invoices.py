"""Exact Record City JP invoices used for the signed-in fold-in."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path

from auction_etl.services.collection_import import copy_costs, parse_purchase_export

FIXTURES = Path(__file__).parent / "fixtures" / "recordcity"


def _parse(name: str):
    return parse_purchase_export((FIXTURES / name).read_text(encoding="utf-8"))


def test_order_1625636053_two_teresa_lps() -> None:
    parsed = _parse("order_1625636053.txt")
    by_id = {row.external_id: row for row in parsed.purchases}
    assert set(by_id) == {"3224142", "3390905"}
    assert by_id["3224142"].paid_amount == Decimal("8480")
    assert by_id["3390905"].paid_amount == Decimal("6480")
    assert by_id["3224142"].catalog_number == "MR-3037"
    assert by_id["3390905"].catalog_number == "MR-2259"
    assert by_id["3224142"].paid_on == date(2025, 4, 8)
    assert by_id["3224142"].order_id == "1625636053"
    ships = [copy_costs(row.billing_note)["shipping"] for row in parsed.purchases]
    assert sum(ships, Decimal("0")) == Decimal("2808")
    assert sum(row.paid_amount for row in parsed.purchases) == Decimal("14960")


def test_order_1695240418_fifty_momoe_lps() -> None:
    parsed = _parse("order_1695240418.txt")
    assert len(parsed.purchases) == 50
    by_id = {row.external_id: row for row in parsed.purchases}
    assert "3211316" in by_id
    assert "2562286" in by_id
    assert by_id["3211316"].catalog_number == "25AH-191"
    assert by_id["2503945"].title  # Yamguchi typo still a line
    assert by_id["2562286"].paid_on == date(2025, 7, 22)
    assert by_id["2562286"].order_id == "1695240418"
    ships = [copy_costs(row.billing_note)["shipping"] for row in parsed.purchases]
    assert sum(ships, Decimal("0")) == Decimal("23750")
    assert sum(row.paid_amount for row in parsed.purchases) == Decimal("37463")


def test_order_7880614_sixty_mixed_lines() -> None:
    parsed = _parse("order_7880614.txt")
    assert len(parsed.purchases) == 60
    by_id = {row.external_id: row for row in parsed.purchases}
    assert "3562388" in by_id
    assert "978551" in by_id
    assert by_id["3562388"].catalog_number == "06SH-682"
    assert by_id["1815059"].paid_on == date(2025, 8, 13)
    assert by_id["1815059"].order_id == "7880614"
    ships = [copy_costs(row.billing_note)["shipping"] for row in parsed.purchases]
    assert sum(ships, Decimal("0")) == Decimal("10416")
    assert sum(row.paid_amount for row in parsed.purchases) == Decimal("28567")
