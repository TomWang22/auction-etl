"""Durable pending purchase queue for headed Buyee/eBay ingest.

Streamlit session state alone does not survive CLI smoke runs or a refresh.
This file bridges fetch → My Collection confirm queue.
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

from auction_etl.services.collection_import import ParsedPurchase
from auction_etl.services.purchase_ingest_state import purchase_ingest_state_dir


def purchase_pending_path(account_id: str) -> Path:
    """Return the pending-queue JSON path for one account."""

    cleaned = str(account_id or "").strip() or "anonymous"
    override = str(os.environ.get("AUCTION_PURCHASE_PENDING_DIR") or "").strip()
    root = Path(override) if override else purchase_ingest_state_dir() / "pending"
    return root / f"{cleaned}.json"


def _encode_value(value: Any) -> Any:
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, date):
        return value.isoformat()
    return value


def _decode_decimal(raw: Any) -> Decimal | None:
    if raw is None or raw == "":
        return None
    try:
        return Decimal(str(raw))
    except Exception:
        return None


def _decode_day(raw: Any) -> date | None:
    text = str(raw or "").strip()
    if not text:
        return None
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


def encode_purchase(purchase: ParsedPurchase) -> dict[str, Any]:
    """Serialize one ParsedPurchase for durable pending storage."""

    payload = asdict(purchase)
    return {key: _encode_value(value) for key, value in payload.items()}


def decode_purchase(payload: dict[str, Any]) -> ParsedPurchase | None:
    """Rebuild one ParsedPurchase from durable pending storage."""

    if not isinstance(payload, dict):
        return None
    external_id = str(payload.get("external_id") or "").strip()
    title = str(payload.get("title") or "").strip()
    source = str(payload.get("source") or "").strip() or "unknown"
    if not external_id and not title:
        return None
    def _optional_bool(key: str) -> bool | None:
        if key not in payload or payload.get(key) is None or payload.get(key) == "":
            return None
        value = payload.get(key)
        if isinstance(value, bool):
            return value
        text = str(value).strip().casefold()
        if text in {"1", "true", "yes"}:
            return True
        if text in {"0", "false", "no"}:
            return False
        return None

    return ParsedPurchase(
        source=source,
        external_id=external_id,
        title=title,
        seller=str(payload.get("seller") or ""),
        paid_amount=_decode_decimal(payload.get("paid_amount")),
        paid_currency=str(payload.get("paid_currency") or "USD"),
        paid_on=_decode_day(payload.get("paid_on")),
        catalog_number=(
            str(payload["catalog_number"]).strip()
            if payload.get("catalog_number")
            else None
        ),
        billing_note=str(payload.get("billing_note") or ""),
        order_id=str(payload.get("order_id") or ""),
        package_item=_decode_decimal(payload.get("package_item")),
        package_shipping=_decode_decimal(payload.get("package_shipping")),
        package_tax=_decode_decimal(payload.get("package_tax")),
        package_total=_decode_decimal(payload.get("package_total")),
        delivered_on=_decode_day(payload.get("delivered_on")),
        condition_media=str(payload.get("condition_media") or ""),
        condition_cover=str(payload.get("condition_cover") or ""),
        insert_present=_optional_bool("insert_present"),
        poster_present=_optional_bool("poster_present"),
        obi=_optional_bool("obi"),
        completeness_notes=str(payload.get("completeness_notes") or ""),
        seller_notes=str(payload.get("seller_notes") or ""),
        artist_name=str(payload.get("artist_name") or ""),
    )


def save_pending_purchases(
    account_id: str,
    purchases: list[ParsedPurchase] | tuple[ParsedPurchase, ...],
    *,
    note: str = "",
) -> Path:
    """Overwrite the durable pending queue for this account."""

    path = purchase_pending_path(account_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "updated_at": (
            datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
        ),
        "note": note,
        "purchases": [encode_purchase(row) for row in purchases],
    }
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def load_pending_purchases(account_id: str) -> list[ParsedPurchase]:
    """Load the durable pending queue, or an empty list."""

    path = purchase_pending_path(account_id)
    if not path.is_file():
        return []
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    if not isinstance(payload, dict):
        return []
    rows: list[ParsedPurchase] = []
    for item in payload.get("purchases") or []:
        purchase = decode_purchase(item if isinstance(item, dict) else {})
        if purchase is not None:
            rows.append(purchase)
    return rows


def clear_pending_purchases(account_id: str) -> None:
    """Remove the durable pending queue file when the collector clears it."""

    path = purchase_pending_path(account_id)
    try:
        path.unlink()
    except FileNotFoundError:
        return
