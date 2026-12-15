"""JSON-friendly collection shelf / acquisition / spend loaders."""

from __future__ import annotations

import math
from dataclasses import is_dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.engine import Engine

from auction_etl.services.collection_acquisition import (
    acquisition_breakdown,
    collection_artist_label,
    collection_package_label,
)
from auction_etl.services.collection_import import (
    hold_import_purchases,
    parse_purchase_export,
)
from auction_etl.services.collection_shelf import (
    classify_purchases,
    mark_listing_purchased,
    save_owned_copy,
)
from auction_etl.services.collection_spend import load_shelf_spend_rows
from auction_etl.services.purchase_ingest_queue import (
    clear_pending_purchases,
    encode_purchase,
    load_pending_purchases,
    save_pending_purchases,
)
from auction_etl.services.tracked_listing_scope import (
    enabled_tracked_artist_names,
    listing_belongs_to_tracked_artists,
)


def _jsonable(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
            return None
        return value
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    return str(value)


def _shelf_query_rows(engine: Engine, account_id: str) -> list[dict[str, Any]]:
    """Raw owned-copy rows with pressing identity when available."""
    with engine.connect() as connection:
        rows = list(
            connection.execute(
                text(
                    """
                    SELECT
                        o.source AS marketplace,
                        o.external_id AS listing_id,
                        o.title,
                        o.seller,
                        o.catalog_number,
                        o.pressing_id,
                        o.paid_amount,
                        o.paid_currency,
                        o.paid_on,
                        o.delivered_on,
                        o.billing_note,
                        o.media_type,
                        o.sale_type,
                        NULLIF(BTRIM(family.display_artist), '') AS artist_name,
                        NULLIF(BTRIM(family.display_title), '') AS album_title,
                        COALESCE(
                            pressing.release_year,
                            family.original_release_year
                        ) AS release_year,
                        pressing.format_detail,
                        pressing.disc_count
                    FROM warehouse.owned_copy o
                    LEFT JOIN warehouse.pressing_identity pressing
                      ON pressing.id = o.pressing_id
                    LEFT JOIN warehouse.release_family family
                      ON family.id = pressing.release_family_id
                    WHERE o.account_id = CAST(:account_id AS uuid)
                    ORDER BY o.paid_on DESC NULLS LAST, o.external_id
                    """
                ),
                {"account_id": account_id},
            ).mappings()
        )
    return [dict(row) for row in rows]


def _filter_tracked_shelf(
    rows: list[dict[str, Any]],
    *,
    tracked_names: tuple[str, ...],
) -> list[dict[str, Any]]:
    if not tracked_names:
        return rows
    kept: list[dict[str, Any]] = []
    for row in rows:
        artist = row.get("artist_name") or collection_artist_label(
            {
                "artist_name": row.get("artist_name"),
                "album_title": row.get("album_title") or row.get("title"),
                "listing_title": row.get("title"),
            }
        )
        if listing_belongs_to_tracked_artists(
            title=row.get("title") or row.get("album_title"),
            artist=artist,
            tracked_names=tracked_names,
        ):
            kept.append(row)
    return kept


def _decade_label(year: object) -> str | None:
    try:
        value = int(year)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    if value < 1900 or value > 2100:
        return None
    start = (value // 10) * 10
    return f"{start}s"


def load_shelf_rows(engine: Engine, account_id: str) -> dict[str, Any]:
    """Owned copies on the shelf for the React Collection page."""
    tracked = enabled_tracked_artist_names(engine, account_id=account_id)
    rows = _filter_tracked_shelf(_shelf_query_rows(engine, account_id), tracked_names=tracked)
    payload = [_jsonable(row) for row in rows]
    return {"rows": payload, "total": len(payload), "tracked_artists": list(tracked)}


def load_shelf_stats(
    engine: Engine,
    account_id: str,
    *,
    grain: str = "year",
) -> dict[str, Any]:
    """LP/EP/artist/decade tallies for the collection shelf."""
    tracked = enabled_tracked_artist_names(engine, account_id=account_id)
    rows = _filter_tracked_shelf(_shelf_query_rows(engine, account_id), tracked_names=tracked)
    enriched: list[dict[str, Any]] = []
    for row in rows:
        item = dict(row)
        item["artist_section"] = item.get("artist_name")
        item["listing_title"] = item.get("title")
        item["stored_sale_type"] = item.get("sale_type")
        enriched.append(item)

    breakdown = acquisition_breakdown(enriched, grain=grain or "year")
    decades: dict[str, int] = {}
    years: list[int] = []
    lp = ep = other = 0
    for row in enriched:
        package = collection_package_label(row)
        if package == "EP":
            ep += 1
        elif (
            "LP" in package
            or package in {"Trifold", "Box set", "Single gatefold"}
        ):
            lp += 1
        else:
            other += 1
        year = row.get("release_year")
        try:
            year_int = int(year) if year is not None else None
        except (TypeError, ValueError):
            year_int = None
        if year_int is not None and 1900 <= year_int <= 2100:
            years.append(year_int)
            label = _decade_label(year_int)
            if label:
                decades[label] = decades.get(label, 0) + 1

    decade_rows = sorted(decades.items(), key=lambda item: item[0])
    return {
        "total": len(enriched),
        "tracked_artists": list(tracked),
        "format_counts": {
            "lp": lp,
            "ep": ep,
            "other": other,
        },
        "year_span": {
            "min": min(years) if years else None,
            "max": max(years) if years else None,
            "with_year": len(years),
        },
        "breakdown": {
            "types": breakdown["types"],
            "shops": breakdown["shops"],
            "packages": breakdown["packages"],
            "periods": breakdown["periods"],
            "artists": breakdown["artists"],
            "undated": breakdown["undated"],
            "decades": decade_rows,
        },
    }


def load_acquisition_rows(engine: Engine, account_id: str) -> dict[str, Any]:
    """Pending purchase confirm queue + recent purchased marks."""
    pending = load_pending_purchases(account_id)
    pending_rows: list[dict[str, Any]] = []
    for item in pending:
        if is_dataclass(item) and not isinstance(item, type):
            raw = encode_purchase(item)
        elif isinstance(item, dict):
            raw = item
        else:
            raw = {"value": str(item)}
        pending_rows.append(_jsonable({**raw, "queue": "pending"}))

    with engine.connect() as connection:
        purchased = list(
            connection.execute(
                text(
                    """
                    SELECT
                        marketplace,
                        listing_id,
                        manual_purchased,
                        manual_purchase_date,
                        manual_purchase_price,
                        manual_purchase_currency,
                        manual_purchase_notes,
                        manual_collector_notes
                    FROM warehouse.auction_collector
                    WHERE account_id = CAST(:account_id AS uuid)
                      AND COALESCE(manual_purchased, false) = true
                    ORDER BY manual_purchase_date DESC NULLS LAST
                    LIMIT 500
                    """
                ),
                {"account_id": account_id},
            ).mappings()
        )
    purchased_rows = [
        _jsonable({**dict(row), "queue": "purchased"}) for row in purchased
    ]
    rows = pending_rows + purchased_rows
    return {
        "rows": rows,
        "total": len(rows),
        "stats": {
            "pending": len(pending_rows),
            "purchased_marks": len(purchased_rows),
        },
    }


def load_spend_rows(engine: Engine, account_id: str) -> dict[str, Any]:
    """Spend chart/table rows from the existing spend service."""
    rows = [_jsonable(row) for row in load_shelf_spend_rows(engine, account_id)]
    return {"rows": rows, "total": len(rows)}


def import_purchase_text(account_id: str, raw: str) -> dict[str, Any]:
    """Parse a pasted Buyee/eBay/Record City page into the durable pending queue."""
    text = str(raw or "").strip()
    if not text:
        return {
            "ok": False,
            "source": "",
            "added": 0,
            "pending": len(load_pending_purchases(account_id)),
            "note": "Paste a purchase page or table first.",
        }
    parsed = parse_purchase_export(text)
    if not parsed.purchases:
        return {
            "ok": False,
            "source": parsed.source or "",
            "added": 0,
            "pending": len(load_pending_purchases(account_id)),
            "note": parsed.note or "No purchases were found on that page.",
        }
    existing = load_pending_purchases(account_id)
    before = {str(getattr(row, "external_id", "") or "") for row in existing}
    merged = hold_import_purchases(parsed.purchases, existing)
    save_pending_purchases(account_id, merged, note=parsed.note or "")
    after = {str(getattr(row, "external_id", "") or "") for row in merged}
    added = len(after - before) if before else len(after)
    return {
        "ok": True,
        "source": parsed.source or "",
        "added": added,
        "pending": len(merged),
        "note": parsed.note or f"Queued {added} purchase(s) from {parsed.source or 'page'}.",
    }


def dismiss_pending_purchase(account_id: str, external_id: str) -> dict[str, Any]:
    """Remove one pending purchase from the durable queue."""
    needle = str(external_id or "").strip()
    if not needle:
        return {"ok": False, "pending": len(load_pending_purchases(account_id)), "note": "Missing id."}
    remaining = [
        row
        for row in load_pending_purchases(account_id)
        if str(getattr(row, "external_id", "") or "").strip() != needle
    ]
    if remaining:
        save_pending_purchases(account_id, remaining)
    else:
        clear_pending_purchases(account_id)
    return {"ok": True, "pending": len(remaining), "note": f"Dismissed {needle}."}


def clear_pending_queue(account_id: str) -> dict[str, Any]:
    """Wipe the durable pending purchase queue."""
    clear_pending_purchases(account_id)
    return {"ok": True, "pending": 0, "note": "Pending queue cleared."}


def classify_pending_queue(engine: Engine, account_id: str) -> dict[str, Any]:
    """Classify durable pending purchases against warehouse listings."""
    pending = load_pending_purchases(account_id)
    matches = classify_purchases(engine, account_id, pending)
    counts: dict[str, int] = {}
    rows: list[dict[str, Any]] = []
    for match in matches:
        status = str(match.status or "")
        counts[status] = counts.get(status, 0) + 1
        purchase = match.purchase
        rows.append(
            _jsonable(
                {
                    "status": status,
                    "reason": match.reason,
                    "marketplace": match.marketplace,
                    "listing_id": match.listing_id,
                    "source": purchase.source,
                    "external_id": purchase.external_id,
                    "title": purchase.title,
                    "paid_amount": purchase.paid_amount,
                    "paid_currency": purchase.paid_currency,
                    "paid_on": purchase.paid_on,
                }
            )
        )
    return {
        "rows": rows,
        "total": len(rows),
        "stats": counts,
        "pending": len(pending),
    }


def land_ready_pending(
    engine: Engine,
    *,
    account_id: str,
    user_id: str,
) -> dict[str, Any]:
    """Mark ready pending purchases as bought; land unambiguous new_copy rows."""
    pending = load_pending_purchases(account_id)
    if not pending:
        return {
            "ok": True,
            "landed": 0,
            "owned": 0,
            "dismissed": 0,
            "pending": 0,
            "note": "Pending queue is empty.",
        }
    matches = classify_purchases(engine, account_id, pending)
    landed = 0
    owned = 0
    dismissed: set[str] = set()
    for match in matches:
        purchase = match.purchase
        external_id = str(purchase.external_id or "").strip()
        if match.status in {"already", "backfill"}:
            if external_id:
                dismissed.add(external_id)
            continue
        if match.status == "ready":
            marketplace = str(match.marketplace or "").strip()
            listing_id = str(match.listing_id or "").strip()
            if not marketplace or not listing_id:
                continue
            mark_listing_purchased(
                engine,
                account_id=account_id,
                user_id=user_id,
                marketplace=marketplace,
                listing_id=listing_id,
                paid_amount=purchase.paid_amount,
                paid_currency=purchase.paid_currency or "USD",
                paid_on=purchase.paid_on,
                billing_note=purchase.billing_note or "",
                title=purchase.title or "",
                delivered_on=purchase.delivered_on,
            )
            landed += 1
            if external_id:
                dismissed.add(external_id)
            continue
        if match.status != "new_copy":
            continue
        # Unambiguous owned-copy landing: exactly one pressing choice, or a catalog.
        pressings = list(match.pressings or ())
        pressing_id = None
        catalog_number = str(purchase.catalog_number or "").strip()
        if len(pressings) == 1:
            pressing_id = int(pressings[0].pressing_id)
            catalog_number = catalog_number or str(pressings[0].catalog_number or "").strip()
        if not catalog_number and pressing_id is None:
            continue
        save_owned_copy(
            engine,
            account_id=account_id,
            purchase=purchase,
            catalog_number=catalog_number,
            pressing_id=pressing_id,
            paid_amount=purchase.paid_amount,
            paid_currency=purchase.paid_currency or "USD",
            paid_on=purchase.paid_on,
        )
        owned += 1
        if external_id:
            dismissed.add(external_id)
    remaining = [
        row
        for row in pending
        if str(getattr(row, "external_id", "") or "").strip() not in dismissed
    ]
    if remaining:
        save_pending_purchases(account_id, remaining)
    else:
        clear_pending_purchases(account_id)
    cleared = max(0, len(dismissed) - landed - owned)
    return {
        "ok": True,
        "landed": landed,
        "owned": owned,
        "dismissed": len(dismissed),
        "pending": len(remaining),
        "note": (
            f"Landed {landed} purchased mark(s)"
            + (f", {owned} owned-copy row(s)" if owned else "")
            + (f", cleared {cleared} already-owned" if cleared else "")
            + f". {len(remaining)} still pending (need catalog / Discogs pick)."
        ),
    }
