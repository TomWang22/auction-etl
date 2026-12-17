"""Sync decision: auto-shelf clear matches, review leftovers, skip noise."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from auction_etl.services.collection_import import ParsedPurchase
from auction_etl.services.collection_shelf import ImportMatch
from auction_etl.services.purchase_sync_classify import (
    decide_sync_outcome,
    partition_sync_decisions,
)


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
    )
    base.update(overrides)
    return ParsedPurchase(**base)


def _match(status: str, purchase: ParsedPurchase | None = None, **kwargs) -> ImportMatch:
    return ImportMatch(
        purchase=purchase or _purchase(),
        status=status,
        marketplace=kwargs.get("marketplace", ""),
        listing_id=kwargs.get("listing_id", ""),
        pressings=kwargs.get("pressings", ()),
        reason=kwargs.get("reason", ""),
    )


TRACKED = ("Teresa Teng", "Momoe Yamaguchi", "Anita Mui")


def test_ready_listing_is_auto_shelf() -> None:
    decision = decide_sync_outcome(
        _match("ready", marketplace="buyee", listing_id="m111"),
        tracked_names=TRACKED,
    )
    assert decision.outcome == "auto_shelf"


def test_backfill_bill_is_auto_shelf() -> None:
    decision = decide_sync_outcome(
        _match("backfill", marketplace="buyee", listing_id="m111"),
        tracked_names=TRACKED,
    )
    assert decision.outcome == "auto_shelf"


def test_new_copy_tracked_artist_is_auto_shelf() -> None:
    decision = decide_sync_outcome(
        _match("new_copy", _purchase(title="テレサ・テン LP AX-7401")),
        tracked_names=TRACKED,
    )
    assert decision.outcome == "auto_shelf"


def test_new_copy_uses_pressing_artist_when_title_is_terse() -> None:
    from auction_etl.services.collection_shelf import PressingChoice

    decision = decide_sync_outcome(
        _match(
            "new_copy",
            _purchase(
                source="ebay",
                external_id="336089377666",
                title="Momoe Legend Model Number 00AH 1021 5 CBS SONY",
                catalog_number="00AH-1021",
            ),
            pressings=(
                PressingChoice(
                    pressing_id=285,
                    catalog_number="00AH 1021~5",
                    artist_name="山口百恵",
                    album_title="Star Legend",
                ),
            ),
        ),
        tracked_names=TRACKED,
    )
    assert decision.outcome == "auto_shelf"


def test_new_copy_unknown_artist_is_review() -> None:
    decision = decide_sync_outcome(
        _match("new_copy", _purchase(title="Random Jazz Quartet live LP")),
        tracked_names=TRACKED,
    )
    assert decision.outcome == "review"


def test_pick_pressing_is_review() -> None:
    decision = decide_sync_outcome(
        _match("pick", reason="More than one pressing"),
        tracked_names=TRACKED,
    )
    assert decision.outcome == "review"


def test_left_out_is_skip() -> None:
    assert (
        decide_sync_outcome(_match("left_out"), tracked_names=TRACKED).outcome
        == "skip"
    )


def test_already_with_facts_is_auto_shelf() -> None:
    """Re-sync fills empty delivered_on / paid_on / bill on owned copies."""
    decision = decide_sync_outcome(
        _match("already", marketplace="ebay", listing_id="m111"),
        tracked_names=TRACKED,
    )
    assert decision.outcome == "auto_shelf"
    assert "fill" in decision.reason


def test_already_without_facts_is_skip() -> None:
    decision = decide_sync_outcome(
        _match(
            "already",
            _purchase(paid_on=None, delivered_on=None, billing_note=""),
            marketplace="ebay",
            listing_id="m111",
        ),
        tracked_names=TRACKED,
    )
    assert decision.outcome == "skip"


def test_incomplete_parse_is_review() -> None:
    decision = decide_sync_outcome(
        _match(
            "new_copy",
            _purchase(external_id="", title="", paid_amount=None),
        ),
        tracked_names=TRACKED,
    )
    assert decision.outcome == "review"


def test_partition_groups_outcomes() -> None:
    matches = [
        _match("ready", _purchase(external_id="a"), marketplace="buyee", listing_id="a"),
        _match("new_copy", _purchase(external_id="b", title="Unknown Band LP")),
        _match(
            "already",
            _purchase(external_id="c", paid_on=None, billing_note=""),
        ),
        _match("left_out", _purchase(external_id="d", title="Pin badge")),
        _match(
            "already",
            _purchase(external_id="e", delivered_on=date(2026, 11, 1)),
            marketplace="ebay",
            listing_id="e",
        ),
    ]
    parts = partition_sync_decisions(matches, tracked_names=TRACKED)
    assert [d.match.purchase.external_id for d in parts.auto_shelf] == ["a", "e"]
    assert [d.match.purchase.external_id for d in parts.review] == ["b"]
    assert {d.match.purchase.external_id for d in parts.skip} == {"c", "d"}
