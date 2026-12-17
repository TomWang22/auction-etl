"""Apply pending: blanks-only fill, stub match, junk dismiss."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

from auction_etl.services.collection_import import (
    ParsedPurchase,
    merge_billing_note_blanks,
)
from auction_etl.services import collection_api as api_mod
from auction_etl.services.collection_shelf import ImportMatch


def test_merge_billing_note_blanks_adds_missing_shipping_keeps_tax() -> None:
    existing = "Tax 3.06 USD\nOrder total 55.05 USD"
    bill = "Shipping 2.99 USD\nTax 9.99 USD\nOrder total 99.00 USD"
    merged = merge_billing_note_blanks(existing, bill)
    assert "Shipping 2.99 USD" in merged
    assert "Tax 3.06 USD" in merged
    assert "Tax 9.99 USD" not in merged
    assert "Order total 55.05 USD" in merged
    assert "Order total 99.00 USD" not in merged


def test_merge_billing_note_blanks_sets_empty_from_bill() -> None:
    bill = "Shipping 18.50 GBP\nOrder total 88.50 GBP"
    assert merge_billing_note_blanks("", bill) == bill
    assert merge_billing_note_blanks("  ", bill) == bill


def _purchase(**overrides) -> ParsedPurchase:
    base = dict(
        source="ebay",
        external_id="335927783383",
        title="TERESA TENG BEST HITS MR3037",
        seller="facerecords",
        paid_amount=Decimal("58.00"),
        paid_currency="USD",
        paid_on=date(2025, 4, 27),
        catalog_number="MR-3037",
        billing_note="Shipping 18 USD\nTax 3.63 USD\nOrder total 79.63 USD",
        delivered_on=date(2025, 5, 1),
    )
    base.update(overrides)
    return ParsedPurchase(**base)


def test_land_ready_fills_blanks_dismisses_junk_lands_ready(monkeypatch) -> None:
    account_id = str(uuid4())
    purchases = (
        _purchase(external_id="already1", catalog_number="AWK-014"),
        _purchase(
            external_id="junk1",
            title="Turn your pre-loved items into extra cash.",
            catalog_number=None,
        ),
        _purchase(external_id="ready1", catalog_number="MR-3037"),
    )
    matches = [
        ImportMatch(
            purchase=purchases[0],
            status="backfill",
            marketplace="discogs",
            listing_id="log:awk014::",
            pressings=(),
            reason="Bill for a copy already on the shelf",
        ),
        ImportMatch(
            purchase=purchases[1],
            status="left_out",
            marketplace="",
            listing_id="",
            pressings=(),
            reason="Not a listing",
        ),
        ImportMatch(
            purchase=purchases[2],
            status="ready",
            marketplace="ebay",
            listing_id="ready1",
            pressings=(),
            reason="",
        ),
    ]
    pending = list(purchases)
    monkeypatch.setattr(api_mod, "load_pending_purchases", lambda _a: pending)
    monkeypatch.setattr(api_mod, "classify_purchases", lambda *a, **k: matches)
    monkeypatch.setattr(api_mod, "_incomplete_stub_by_catalog", lambda *a, **k: {})

    filled: list[dict] = []
    marked: list[dict] = []
    saved_remaining: list = []

    def fake_fill(*_args, **kwargs):
        filled.append(kwargs)
        return 1

    def fake_mark(*_args, **kwargs):
        marked.append(kwargs)

    monkeypatch.setattr(api_mod, "fill_purchase_blanks_only", fake_fill)
    monkeypatch.setattr(api_mod, "mark_listing_purchased", fake_mark)
    monkeypatch.setattr(api_mod, "anatomy_values_from_purchase", lambda p: {})
    monkeypatch.setattr(api_mod, "save_copy_anatomy", lambda **k: 0)
    monkeypatch.setattr(api_mod, "match_shelf_discogs", lambda **k: {"note": ""})
    monkeypatch.setattr(
        api_mod,
        "save_pending_purchases",
        lambda _a, rows, **kw: saved_remaining.append(list(rows)),
    )
    monkeypatch.setattr(api_mod, "clear_pending_purchases", lambda _a: None)

    result = api_mod.land_ready_pending(
        engine=SimpleNamespace(),
        account_id=account_id,
        user_id=str(uuid4()),
    )
    assert result["ok"] is True
    assert result["filled"] == 1
    assert result["landed"] == 1
    assert result["dismissed"] >= 2  # backfill + junk (+ ready counted in dismissed set)
    assert len(filled) == 1
    assert filled[0]["listing_id"] == "log:awk014::"
    assert len(marked) == 1
    assert marked[0]["listing_id"] == "ready1"
    # junk + applied rows cleared; nothing left if all three handled
    assert result["pending"] == 0
