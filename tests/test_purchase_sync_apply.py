"""Apply purchase sync: auto-shelf clear matches, queue leftovers."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from types import SimpleNamespace

from auction_etl.services.collection_import import ParsedPurchase
from auction_etl.services.collection_shelf import ImportMatch
from auction_etl.services import purchase_sync_apply as apply_mod


def _purchase(**overrides) -> ParsedPurchase:
    base = dict(
        source="buyee",
        external_id="m111",
        title="テレサ・テン / 演歌のメッセージ",
        seller="JDirectItems",
        paid_amount=Decimal("1000"),
        paid_currency="JPY",
        paid_on=date(2026, 10, 1),
        catalog_number="AX-7401",
        billing_note="Shipping 500 JPY",
    )
    base.update(overrides)
    return ParsedPurchase(**base)


def test_apply_auto_shelves_ready_and_queues_unknown(monkeypatch) -> None:
    purchases = (
        _purchase(external_id="m_ready", title="テレサ・テン LP"),
        _purchase(external_id="m_unk", title="Unknown Band live LP"),
        _purchase(external_id="m_old", title="テレサ・テン old"),
    )
    matches = [
        ImportMatch(
            purchase=purchases[0],
            status="ready",
            marketplace="buyee",
            listing_id="m_ready",
            pressings=(),
            reason="",
        ),
        ImportMatch(
            purchase=purchases[1],
            status="new_copy",
            marketplace="",
            listing_id="",
            pressings=(),
            reason="",
        ),
        ImportMatch(
            purchase=purchases[2],
            status="already",
            marketplace="buyee",
            listing_id="m_old",
            pressings=(),
            reason="Already on your shelf",
        ),
    ]
    monkeypatch.setattr(apply_mod, "classify_purchases", lambda *a, **k: matches)
    monkeypatch.setattr(
        apply_mod,
        "enabled_tracked_artist_names",
        lambda *a, **k: ("Teresa Teng",),
    )

    marked: list[tuple] = []
    owned: list[tuple] = []
    bills: list[list] = []
    filled: list[dict] = []

    def fake_mark(*args, **kwargs):
        marked.append(kwargs)

    def fake_owned(*args, **kwargs):
        owned.append(kwargs)

    def fake_bill(*args, **kwargs):
        bills.append(kwargs.get("copies") or [])

    def fake_fill(*args, **kwargs):
        filled.append(kwargs)
        return 1

    monkeypatch.setattr(apply_mod, "mark_listing_purchased", fake_mark)
    monkeypatch.setattr(apply_mod, "save_owned_copy", fake_owned)
    monkeypatch.setattr(apply_mod, "save_package_bill", fake_bill)
    monkeypatch.setattr(apply_mod, "fill_owned_purchase_facts", fake_fill)
    monkeypatch.setattr(
        apply_mod,
        "save_pending_purchases",
        lambda account_id, rows, **kw: SimpleNamespace(
            path=f"/tmp/{account_id}.json", n=len(rows)
        ),
    )

    result = apply_mod.apply_purchase_sync(
        engine=SimpleNamespace(),
        account_id="acct-1",
        user_id="user-1",
        purchases=purchases,
    )
    # ready + already (has billing_note) both auto-shelf; unknown goes to review
    assert result.shelved_count == 2
    assert result.skipped_count == 0
    assert result.review_count == 1
    assert [p.external_id for p in result.review_purchases] == ["m_unk"]
    assert len(marked) == 1
    assert marked[0]["listing_id"] == "m_ready"
    assert owned == []
    assert len(filled) == 1
    assert filled[0]["listing_id"] == "m_old"


def test_apply_groups_package_bills_by_order_id(monkeypatch) -> None:
    """Unrelated Buyee packages must not share one collection_bill header."""

    a = _purchase(
        external_id="m1",
        title="テレサ・テン A",
        order_id="package:m1+m2",
        package_shipping=Decimal("1000"),
        package_tax=Decimal("100"),
        package_total=Decimal("5000"),
        package_item=Decimal("2000"),
    )
    b = _purchase(
        external_id="m2",
        title="テレサ・テン B",
        order_id="package:m1+m2",
        package_shipping=Decimal("1000"),
        package_tax=Decimal("100"),
        package_total=Decimal("5000"),
        package_item=Decimal("2000"),
    )
    c = _purchase(
        external_id="m3",
        title="テレサ・テン C",
        order_id="package:m3",
        package_shipping=Decimal("500"),
        package_total=Decimal("2000"),
        package_item=Decimal("1000"),
    )
    matches = [
        ImportMatch(
            purchase=row,
            status="new_copy",
            marketplace="",
            listing_id="",
            pressings=(),
            reason="",
        )
        for row in (a, b, c)
    ]
    monkeypatch.setattr(apply_mod, "classify_purchases", lambda *a, **k: matches)
    monkeypatch.setattr(
        apply_mod,
        "enabled_tracked_artist_names",
        lambda *a, **k: ("Teresa Teng",),
    )
    monkeypatch.setattr(apply_mod, "save_owned_copy", lambda *a, **k: None)
    monkeypatch.setattr(apply_mod, "mark_listing_purchased", lambda *a, **k: None)
    monkeypatch.setattr(apply_mod, "clear_pending_purchases", lambda *a, **k: None)
    monkeypatch.setattr(apply_mod, "save_pending_purchases", lambda *a, **k: None)

    bill_calls: list[list] = []

    def fake_bill(*args, **kwargs):
        bill_calls.append(list(kwargs.get("copies") or []))

    monkeypatch.setattr(apply_mod, "save_package_bill", fake_bill)

    apply_mod.apply_purchase_sync(
        engine=SimpleNamespace(),
        account_id="acct-1",
        user_id="user-1",
        purchases=(a, b, c),
    )
    assert len(bill_calls) == 2
    sizes = sorted(len(group) for group in bill_calls)
    assert sizes == [1, 2]
    twin = next(group for group in bill_calls if len(group) == 2)
    assert {copy[2].external_id for copy in twin} == {"m1", "m2"}


def test_apply_new_copy_tracked_uses_owned_copy(monkeypatch) -> None:
    purchase = _purchase(external_id="m_new", title="テレサ・テン / 全曲集 LP")
    matches = [
        ImportMatch(
            purchase=purchase,
            status="new_copy",
            marketplace="",
            listing_id="",
            pressings=(),
            reason="",
        )
    ]
    monkeypatch.setattr(apply_mod, "classify_purchases", lambda *a, **k: matches)
    monkeypatch.setattr(
        apply_mod,
        "enabled_tracked_artist_names",
        lambda *a, **k: ("Teresa Teng",),
    )
    owned: list[dict] = []
    monkeypatch.setattr(
        apply_mod,
        "save_owned_copy",
        lambda *a, **k: owned.append(k),
    )
    monkeypatch.setattr(apply_mod, "mark_listing_purchased", lambda *a, **k: None)
    monkeypatch.setattr(apply_mod, "save_package_bill", lambda *a, **k: None)
    monkeypatch.setattr(
        apply_mod,
        "save_pending_purchases",
        lambda *a, **k: None,
    )
    monkeypatch.setattr(apply_mod, "clear_pending_purchases", lambda *a, **k: None)

    result = apply_mod.apply_purchase_sync(
        engine=SimpleNamespace(),
        account_id="acct-1",
        user_id="user-1",
        purchases=(purchase,),
    )
    assert result.shelved_count == 1
    assert result.review_count == 0
    assert owned[0]["purchase"].external_id == "m_new"
    assert owned[0]["catalog_number"] == "AX-7401"
