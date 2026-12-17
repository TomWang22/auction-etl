"""Decide auto-shelf vs review vs skip for one-click purchase sync."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Sequence

from auction_etl.services.collection_shelf import ImportMatch
from auction_etl.services.discogs_identity import canonical_artist_key
from auction_etl.services.tracked_listing_scope import (
    listing_belongs_to_tracked_artists,
)

SyncOutcome = Literal["auto_shelf", "review", "skip"]


@dataclass(frozen=True)
class SyncDecision:
    """One purchase sync classification."""

    outcome: SyncOutcome
    match: ImportMatch
    reason: str = ""


@dataclass(frozen=True)
class SyncPartition:
    """Purchases grouped by sync outcome."""

    auto_shelf: tuple[SyncDecision, ...]
    review: tuple[SyncDecision, ...]
    skip: tuple[SyncDecision, ...]


def _incomplete_purchase(match: ImportMatch) -> bool:
    purchase = match.purchase
    external_id = str(purchase.external_id or "").strip()
    title = str(purchase.title or "").strip()
    return not external_id and not title


def decide_sync_outcome(
    match: ImportMatch,
    *,
    tracked_names: Sequence[str],
) -> SyncDecision:
    """Map an ImportMatch into auto_shelf, review, or skip."""

    status = str(match.status or "").strip()
    if status == "left_out":
        return SyncDecision(
            outcome="skip",
            match=match,
            reason=match.reason or status,
        )
    if status == "already":
        purchase = match.purchase
        # Re-sync still COALESCE-fills empty paid_on / delivered_on / bills.
        if (
            purchase.delivered_on is not None
            or purchase.paid_on is not None
            or str(purchase.billing_note or "").strip()
        ):
            return SyncDecision(
                outcome="auto_shelf",
                match=match,
                reason="fill empty shelf facts",
            )
        return SyncDecision(
            outcome="skip",
            match=match,
            reason=match.reason or status,
        )
    if status in {"ready", "backfill"}:
        return SyncDecision(
            outcome="auto_shelf",
            match=match,
            reason=match.reason or status,
        )
    if status == "pick":
        return SyncDecision(
            outcome="review",
            match=match,
            reason=match.reason or "pick pressing",
        )
    if _incomplete_purchase(match):
        return SyncDecision(
            outcome="review",
            match=match,
            reason="incomplete parse",
        )
    if status == "new_copy":
        purchase = match.purchase
        tracked_keys = {
            canonical_artist_key(name)
            for name in tracked_names
            if canonical_artist_key(name)
        }
        # Matched pressing artist (山口百恵 ≡ Momoe Yamaguchi) wins even when
        # the hammer title is terse ("Momoe Legend …") and omits the surname.
        for choice in match.pressings:
            key = canonical_artist_key(getattr(choice, "artist_name", None))
            if key and key in tracked_keys:
                return SyncDecision(
                    outcome="auto_shelf",
                    match=match,
                    reason="tracked artist",
                )
        if listing_belongs_to_tracked_artists(
            title=purchase.title,
            artist=None,
            tracked_names=tracked_names,
        ):
            return SyncDecision(
                outcome="auto_shelf",
                match=match,
                reason="tracked artist",
            )
        return SyncDecision(
            outcome="review",
            match=match,
            reason="artist unclear",
        )
    return SyncDecision(
        outcome="review",
        match=match,
        reason=match.reason or status or "unknown",
    )


def partition_sync_decisions(
    matches: Sequence[ImportMatch],
    *,
    tracked_names: Sequence[str],
) -> SyncPartition:
    """Classify every ImportMatch and group by outcome."""

    auto_shelf: list[SyncDecision] = []
    review: list[SyncDecision] = []
    skip: list[SyncDecision] = []
    for match in matches:
        decision = decide_sync_outcome(match, tracked_names=tracked_names)
        if decision.outcome == "auto_shelf":
            auto_shelf.append(decision)
        elif decision.outcome == "review":
            review.append(decision)
        else:
            skip.append(decision)
    return SyncPartition(
        auto_shelf=tuple(auto_shelf),
        review=tuple(review),
        skip=tuple(skip),
    )
