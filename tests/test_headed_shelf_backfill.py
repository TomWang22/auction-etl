"""Headed Sync eBay/Buyee fills empty facts on already-owned copies."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from types import SimpleNamespace

from auction_etl.services.collection_import import ParsedPurchase
from auction_etl.services.collection_shelf import ImportMatch
from auction_etl.services import collection_api as api_mod


def _purchase(**overrides) -> ParsedPurchase:
    base = dict(
        source="ebay",
        external_id="111",
        title="Momoe Yamaguchi LP",
        seller="seller",
        paid_amount=Decimal("20"),
        paid_currency="USD",
        paid_on=date(2026, 10, 1),
        delivered_on=date(2026, 10, 15),
        catalog_number="",
        billing_note="Shipping 5 USD",
    )
    base.update(overrides)
    return ParsedPurchase(**base)


def test_headed_backfill_fills_already_and_skips_ready(monkeypatch) -> None:
    purchases = (
        _purchase(external_id="owned"),
        _purchase(external_id="ready", billing_note=""),
    )
    matches = [
        ImportMatch(
            purchase=purchases[0],
            status="already",
            marketplace="ebay",
            listing_id="owned",
            pressings=(),
            reason="Already on your shelf",
        ),
        ImportMatch(
            purchase=purchases[1],
            status="ready",
            marketplace="ebay",
            listing_id="ready",
            pressings=(),
            reason="",
        ),
    ]
    filled: list[dict] = []
    saved: list[list] = []

    monkeypatch.setattr(api_mod, "classify_purchases", lambda *a, **k: matches)
    monkeypatch.setattr(
        api_mod,
        "fill_owned_purchase_facts",
        lambda *a, **k: filled.append(k) or 1,
    )
    monkeypatch.setattr(
        api_mod,
        "load_pending_purchases",
        lambda _aid: list(purchases),
    )
    monkeypatch.setattr(
        api_mod,
        "save_pending_purchases",
        lambda _aid, rows, **_k: saved.append(list(rows)),
    )
    monkeypatch.setattr(api_mod, "clear_pending_purchases", lambda _aid: None)

    result = api_mod._apply_headed_shelf_backfill(
        SimpleNamespace(),
        account_id="acct-1",
        user_id="user-1",
        purchases=list(purchases),
    )
    assert result["shelved"] == 1
    assert result["backfilled"] == 1
    assert result["cleared"] == 1
    assert filled[0]["listing_id"] == "owned"
    assert len(saved) == 1
    assert [row.external_id for row in saved[0]] == ["ready"]


def test_headed_backfill_fills_backfill_status(monkeypatch) -> None:
    purchase = _purchase(external_id="bill")
    matches = [
        ImportMatch(
            purchase=purchase,
            status="backfill",
            marketplace="buyee",
            listing_id="bill",
            pressings=(),
            reason="Bill for a copy already on the shelf",
        )
    ]
    cleared: list[str] = []
    monkeypatch.setattr(api_mod, "classify_purchases", lambda *a, **k: matches)
    monkeypatch.setattr(
        api_mod,
        "fill_owned_purchase_facts",
        lambda *a, **k: 2,
    )
    monkeypatch.setattr(
        api_mod,
        "load_pending_purchases",
        lambda _aid: [purchase],
    )
    monkeypatch.setattr(
        api_mod,
        "clear_pending_purchases",
        lambda aid: cleared.append(aid),
    )
    monkeypatch.setattr(
        api_mod,
        "save_pending_purchases",
        lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("expected clear")),
    )
    result = api_mod._apply_headed_shelf_backfill(
        SimpleNamespace(),
        account_id="acct-1",
        user_id="user-1",
        purchases=[purchase],
    )
    assert result["shelved"] == 1
    assert result["cleared"] == 1
    assert cleared == ["acct-1"]
