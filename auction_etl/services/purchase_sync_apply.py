"""Apply one-click purchase sync: shelf clear matches, queue leftovers."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import Sequence

from sqlalchemy.engine import Engine

from auction_etl.services.collection_import import ParsedPurchase
from auction_etl.services.collection_shelf import (
    ImportMatch,
    bill_copy_identity,
    classify_purchases,
    fill_owned_purchase_facts,
    mark_listing_purchased,
    save_owned_copy,
    save_package_bill,
)
from auction_etl.services.purchase_ingest_queue import (
    clear_pending_purchases,
    save_pending_purchases,
)
from auction_etl.services.purchase_sync_classify import (
    SyncDecision,
    partition_sync_decisions,
)
from auction_etl.services.tracked_listing_scope import enabled_tracked_artist_names

PackageCopy = tuple[str, str, ParsedPurchase]


@dataclass(frozen=True)
class PurchaseSyncApplyResult:
    """Outcome of applying sync decisions to the shelf / review queue."""

    shelved_count: int
    review_count: int
    skipped_count: int
    review_purchases: tuple[ParsedPurchase, ...]
    note: str


def package_bill_group_key(purchase: ParsedPurchase) -> str:
    """Group copies that share one Buyee/eBay package invoice.

    Unrelated packages must not land in one collection_bill header — that
    inflates package_shipping / grand_total on every shelf row.
    """

    order_id = str(purchase.order_id or "").strip()
    if order_id:
        return f"order:{order_id}"
    if (
        purchase.package_shipping is not None
        or purchase.package_tax is not None
        or purchase.package_total is not None
    ):
        return "pkg:" + "|".join(
            (
                str(purchase.package_item),
                str(purchase.package_shipping),
                str(purchase.package_tax),
                str(purchase.package_total),
                str(purchase.paid_on),
                str(purchase.source or ""),
            )
        )
    return f"solo:{purchase.source}:{purchase.external_id}"


def group_package_bill_copies(
    copies: Sequence[PackageCopy],
) -> list[list[PackageCopy]]:
    """Split shelf copies into one save_package_bill batch per package."""

    buckets: dict[str, list[PackageCopy]] = defaultdict(list)
    order: list[str] = []
    for copy in copies:
        key = package_bill_group_key(copy[2])
        if key not in buckets:
            order.append(key)
        buckets[key].append(copy)
    return [buckets[key] for key in order]


def _pressing_id(match: ImportMatch) -> int | None:
    if len(match.pressings) != 1:
        return None
    choice = match.pressings[0]
    value = getattr(choice, "pressing_id", None)
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _apply_one_auto(
    engine: Engine,
    *,
    account_id: str,
    user_id: str,
    decision: SyncDecision,
    package_copies: list[PackageCopy],
) -> None:
    match = decision.match
    purchase = match.purchase
    status = str(match.status or "").strip()
    catalog = str(purchase.catalog_number or "").strip()
    paid_amount = purchase.paid_amount
    paid_currency = str(purchase.paid_currency or "USD")
    paid_on = purchase.paid_on

    if status in {"backfill", "already"}:
        # Already on the shelf: fill empty shipping/tax notes and delivered_on.
        fill_owned_purchase_facts(
            engine,
            account_id=account_id,
            purchase=purchase,
            marketplace=str(match.marketplace or purchase.source),
            listing_id=str(match.listing_id or purchase.external_id),
            user_id=user_id,
        )
        return

    if status == "ready" and match.marketplace and match.listing_id:
        mark_listing_purchased(
            engine,
            account_id=account_id,
            user_id=user_id,
            marketplace=match.marketplace,
            listing_id=match.listing_id,
            paid_amount=paid_amount,
            paid_currency=paid_currency,
            paid_on=paid_on,
            billing_note=purchase.billing_note,
            title=purchase.title,
            delivered_on=purchase.delivered_on,
        )
        market, listing = bill_copy_identity(
            match.marketplace,
            match.listing_id,
            purchase,
        )
        if market and listing:
            package_copies.append((market, listing, purchase))
        return

    # new_copy (and ready without listing — defensive)
    save_owned_copy(
        engine,
        account_id=account_id,
        purchase=purchase,
        catalog_number=catalog,
        pressing_id=_pressing_id(match),
        paid_amount=paid_amount,
        paid_currency=paid_currency,
        paid_on=paid_on,
    )
    market, listing = bill_copy_identity("", "", purchase)
    if market and listing and str(purchase.billing_note or "").strip():
        package_copies.append((market, listing, purchase))


def apply_purchase_sync(
    engine: Engine,
    *,
    account_id: str,
    user_id: str,
    purchases: Sequence[ParsedPurchase],
    tracked_names: Sequence[str] | None = None,
    persist_review: bool = True,
) -> PurchaseSyncApplyResult:
    """Classify purchases, auto-shelf clears, persist leftovers for review."""

    rows = tuple(purchases)
    if not rows:
        if persist_review:
            clear_pending_purchases(account_id)
        return PurchaseSyncApplyResult(
            shelved_count=0,
            review_count=0,
            skipped_count=0,
            review_purchases=(),
            note="No purchases to sync.",
        )

    names = (
        tuple(tracked_names)
        if tracked_names is not None
        else enabled_tracked_artist_names(engine, account_id=account_id)
    )
    matches = classify_purchases(engine, account_id, rows)
    parts = partition_sync_decisions(matches, tracked_names=names)

    package_copies: list[PackageCopy] = []
    for decision in parts.auto_shelf:
        _apply_one_auto(
            engine,
            account_id=account_id,
            user_id=user_id,
            decision=decision,
            package_copies=package_copies,
        )
    for group in group_package_bill_copies(package_copies):
        save_package_bill(
            engine,
            account_id=account_id,
            copies=group,
            user_id=user_id,
        )

    review_purchases = tuple(
        decision.match.purchase for decision in parts.review
    )
    if persist_review:
        if review_purchases:
            save_pending_purchases(
                account_id,
                review_purchases,
                note="purchase-sync review leftovers",
            )
        else:
            clear_pending_purchases(account_id)

    note = (
        f"shelved={len(parts.auto_shelf)}; "
        f"review={len(parts.review)}; "
        f"skipped={len(parts.skip)}"
    )
    return PurchaseSyncApplyResult(
        shelved_count=len(parts.auto_shelf),
        review_count=len(parts.review),
        skipped_count=len(parts.skip),
        review_purchases=review_purchases,
        note=note,
    )
