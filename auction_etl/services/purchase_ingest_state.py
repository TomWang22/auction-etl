"""Account-scoped watermarks and dismiss lists for headed purchase ingest."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


def purchase_ingest_state_dir() -> Path:
    """Return the directory that stores per-account ingest state JSON."""

    override = str(os.environ.get("AUCTION_PURCHASE_INGEST_STATE_DIR") or "").strip()
    if override:
        return Path(override)
    return Path.home() / ".auction-etl" / "runtime" / "purchase-ingest"


@dataclass
class PurchaseIngestState:
    """Durable cursors and dismissals for one account."""

    dismissed_package_ids: set[str] = field(default_factory=set)
    dismissed_ebay_order_ids: set[str] = field(default_factory=set)
    ingested_package_ids: set[str] = field(default_factory=set)
    ebay_watermark: str | None = None

    def to_json(self) -> dict[str, Any]:
        return {
            "dismissed_package_ids": sorted(self.dismissed_package_ids),
            "dismissed_ebay_order_ids": sorted(self.dismissed_ebay_order_ids),
            "ingested_package_ids": sorted(self.ingested_package_ids),
            "ebay_watermark": self.ebay_watermark,
        }

    @classmethod
    def from_json(cls, payload: dict[str, Any] | None) -> PurchaseIngestState:
        data = payload or {}
        return cls(
            dismissed_package_ids={
                str(item) for item in (data.get("dismissed_package_ids") or []) if str(item).strip()
            },
            dismissed_ebay_order_ids={
                str(item)
                for item in (data.get("dismissed_ebay_order_ids") or [])
                if str(item).strip()
            },
            ingested_package_ids={
                str(item) for item in (data.get("ingested_package_ids") or []) if str(item).strip()
            },
            ebay_watermark=(
                str(data["ebay_watermark"]).strip()
                if data.get("ebay_watermark")
                else None
            ),
        )


def _state_path(account_id: str) -> Path:
    cleaned = str(account_id or "").strip() or "anonymous"
    return purchase_ingest_state_dir() / f"{cleaned}.json"


def load_purchase_ingest_state(account_id: str) -> PurchaseIngestState:
    """Load ingest state for an account, or an empty state."""

    path = _state_path(account_id)
    if not path.is_file():
        return PurchaseIngestState()
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return PurchaseIngestState()
    if not isinstance(payload, dict):
        return PurchaseIngestState()
    return PurchaseIngestState.from_json(payload)


def save_purchase_ingest_state(
    account_id: str,
    state: PurchaseIngestState,
) -> Path:
    """Persist ingest state; return the file path written."""

    path = _state_path(account_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(state.to_json(), indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return path


def is_dismissed(state: PurchaseIngestState, package_id: str) -> bool:
    """Return whether a Buyee package id was dismissed by the collector."""

    return str(package_id or "").strip() in state.dismissed_package_ids


def dismiss_package(
    state: PurchaseIngestState,
    package_id: str,
) -> PurchaseIngestState:
    """Mark a Buyee package id as dismissed (skip on later headed runs)."""

    cleaned = str(package_id or "").strip()
    if not cleaned:
        return state
    updated = set(state.dismissed_package_ids)
    updated.add(cleaned)
    state.dismissed_package_ids = updated
    return state


def undismiss_package(
    state: PurchaseIngestState,
    package_id: str,
) -> PurchaseIngestState:
    """Remove a Buyee package id from the dismiss list."""

    cleaned = str(package_id or "").strip()
    updated = set(state.dismissed_package_ids)
    updated.discard(cleaned)
    state.dismissed_package_ids = updated
    return state


def dismiss_ebay_order(
    state: PurchaseIngestState,
    order_id: str,
) -> PurchaseIngestState:
    """Mark an eBay order id as dismissed for later headed runs."""

    cleaned = str(order_id or "").strip()
    if not cleaned:
        return state
    updated = set(state.dismissed_ebay_order_ids)
    updated.add(cleaned)
    state.dismissed_ebay_order_ids = updated
    return state


def leave_out_pending_ids(
    pending_ids: list[str] | tuple[str, ...],
    already_done: set[str],
    to_leave_out: list[str] | tuple[str, ...],
) -> set[str]:
    """Return the new done-id set after leaving out selected (or all) pending rows."""

    done = {str(item) for item in already_done}
    pending = [str(item) for item in pending_ids if str(item).strip()]
    targets = [str(item) for item in to_leave_out if str(item).strip()]
    if "*" in targets:
        done.update(pending)
        return done
    done.update(targets)
    return done
