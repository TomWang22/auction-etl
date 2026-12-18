"""JSON-friendly collection shelf / acquisition / spend loaders."""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import is_dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.engine import Engine

from auction_etl.services.collection_acquisition import (
    _row_is_multi_artist,
    acquisition_breakdown,
    collection_artist_label,
    collection_package_label,
)
from auction_etl.services.collection_import import (
    ParsedPurchase,
    bill_usd_rate,
    hold_import_purchases,
    logged_purchase,
    parse_purchase_export,
    purchase_media,
    to_usd,
)
from auction_etl.services.discogs_identity import catalog_token
from auction_etl.services.fx import rate_on
from auction_etl.services.collection_shelf import (
    anatomy_values_from_choice,
    backfill_empty_log_facts_from_shop_owned,
    classify_purchases,
    ensure_anatomy_copy,
    fill_owned_purchase_facts,
    fill_purchase_blanks_only,
    link_unique_local_pressings,
    mark_listing_purchased,
    fill_same_catalog_identities,
    propagate_catalog_identity_to_siblings,
    save_copy_anatomy,
    save_owned_copy,
    seed_inventory_alias_catalogs,
)
from auction_etl.services.discogs_fill import apply_release_choice
from auction_etl.services.discogs_identity import fold_catalog
from auction_etl.services.collection_spend import (
    cost_breakdown_by_marketplace,
    enrich_spend_rows,
    load_shelf_spend_rows,
)
from auction_etl.services.purchase_ingest_buyee import fetch_buyee_packages_headed
from auction_etl.services.purchase_ingest_ebay import fetch_ebay_purchases_headed
from auction_etl.services.purchase_ingest_queue import (
    clear_pending_purchases,
    encode_purchase,
    load_pending_purchases,
    save_pending_purchases,
)
from auction_etl.services.purchase_ingest_state import (
    load_purchase_ingest_state,
    save_purchase_ingest_state,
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


# Purchase channels for My collection — Gripsweat is sold-comp data, not a shop.
_SHELF_PURCHASE_SOURCES = frozenset(
    {
        "ebay",
        "buyee",
        "discogs",
        "recordcity",
        "facebook",
        "log",
        "typed",
    }
)


def _shelf_query_rows(engine: Engine, account_id: str) -> list[dict[str, Any]]:
    """Shelf rows: owned_copy plus purchased collector stubs (Streamlit parity).

    ``save_copy_anatomy`` promotes an owned_copy into auction_collector and
    deletes the owned_copy row — so Facebook / log / Discogs typed copies only
    stay visible when the shelf also reads collector purchases.

    Gripsweat is excluded: it mirrors eBay sold comps and must not appear as
    a purchase source (ebay / buyee / discogs / recordcity / facebook only).
    """
    with engine.connect() as connection:
        rows = list(
            connection.execute(
                text(
                    """
                    SELECT
                        marketplace,
                        listing_id,
                        title,
                        seller,
                        catalog_number,
                        pressing_id,
                        paid_amount,
                        paid_currency,
                        paid_on,
                        delivered_on,
                        billing_note,
                        media_type,
                        sale_type,
                        artist_name,
                        album_title,
                        release_year,
                        format_detail,
                        disc_count,
                        manual_condition_media,
                        manual_condition_cover,
                        manual_obi,
                        manual_insert_present,
                        manual_poster_present,
                        manual_sealed,
                        manual_completeness_notes,
                        manual_collector_notes,
                        manual_pressing_type,
                        manual_verdict,
                        manual_rental,
                        manual_sticker,
                        manual_region,
                        manual_disc_count,
                        manual_media_type,
                        identity_status,
                        discogs_thumb_url,
                        listing_image_url,
                        auction_url
                    FROM (
                    SELECT
                        o.source AS marketplace,
                        o.external_id AS listing_id,
                        o.title,
                        o.seller,
                        COALESCE(
                            NULLIF(BTRIM(collector.manual_catalog_number), ''),
                            o.catalog_number
                        ) AS catalog_number,
                        o.pressing_id,
                        COALESCE(
                            o.paid_amount,
                            collector.manual_purchase_price
                        ) AS paid_amount,
                        COALESCE(
                            NULLIF(BTRIM(o.paid_currency), ''),
                            NULLIF(BTRIM(collector.manual_purchase_currency), '')
                        ) AS paid_currency,
                        COALESCE(
                            o.paid_on,
                            collector.manual_purchase_date
                        ) AS paid_on,
                        COALESCE(
                            o.delivered_on,
                            collector.manual_delivered_on
                        ) AS delivered_on,
                        COALESCE(
                            NULLIF(BTRIM(o.billing_note), ''),
                            NULLIF(BTRIM(collector.manual_purchase_notes), '')
                        ) AS billing_note,
                        o.media_type,
                        o.sale_type,
                        NULLIF(BTRIM(family.display_artist), '') AS artist_name,
                        NULLIF(BTRIM(family.display_title), '') AS album_title,
                        CASE
                            WHEN COALESCE(o.catalog_number, '')
                                 ~* '^(UPJY|UPCY|UPBH|UICY|UICZ|MHCL|PROT)[- ]?'
                            THEN pressing.release_year
                            ELSE LEAST(
                                pressing.release_year,
                                family.original_release_year
                            )
                        END AS release_year,
                        pressing.format_detail,
                        pressing.disc_count,
                        collector.manual_condition_media,
                        collector.manual_condition_cover,
                        collector.manual_obi,
                        collector.manual_insert_present,
                        collector.manual_poster_present,
                        collector.manual_sealed,
                        collector.manual_completeness_notes,
                        collector.manual_collector_notes,
                        collector.manual_pressing_type,
                        collector.manual_verdict,
                        collector.manual_rental,
                        collector.manual_sticker,
                        collector.manual_region,
                        collector.manual_disc_count,
                        collector.manual_media_type,
                        sale.identity_status,
                        COALESCE(
                            NULLIF(BTRIM(sale.discogs_thumb_url), ''),
                            NULLIF(BTRIM(listing.discogs_thumb_url), '')
                        ) AS discogs_thumb_url,
                        NULLIF(BTRIM(listing.image_url), '') AS listing_image_url,
                        NULLIF(BTRIM(listing.auction_url), '') AS auction_url,
                        1 AS shelf_rank
                    FROM warehouse.owned_copy o
                    LEFT JOIN warehouse.pressing_identity pressing
                      ON pressing.id = o.pressing_id
                    LEFT JOIN warehouse.release_family family
                      ON family.id = pressing.release_family_id
                    LEFT JOIN warehouse.auction_collector collector
                      ON collector.account_id = o.account_id
                     AND lower(btrim(collector.marketplace::text)) =
                         lower(btrim(o.source))
                     AND collector.listing_id::text = o.external_id::text
                    LEFT JOIN warehouse.auction_collector_effective sale
                      ON sale.marketplace::text = collector.marketplace::text
                     AND sale.listing_id::text = collector.listing_id::text
                    LEFT JOIN warehouse.auction listing
                      ON listing.marketplace::text = o.source::text
                     AND listing.listing_id::text = o.external_id::text
                    WHERE o.account_id = CAST(:account_id AS uuid)
                      AND lower(btrim(o.source)) IN (
                        'ebay', 'buyee', 'discogs', 'recordcity',
                        'facebook', 'log', 'typed'
                      )

                    UNION ALL

                    SELECT
                        owned.marketplace::text AS marketplace,
                        owned.listing_id::text AS listing_id,
                        COALESCE(
                            NULLIF(BTRIM(sale.title), ''),
                            NULLIF(BTRIM(a.title), ''),
                            owned.listing_id::text
                        ) AS title,
                        COALESCE(
                            NULLIF(BTRIM(sale.seller), ''),
                            NULLIF(BTRIM(a.seller), '')
                        ) AS seller,
                        COALESCE(
                            NULLIF(BTRIM(owned.manual_catalog_number), ''),
                            NULLIF(BTRIM(sale.effective_catalog_number), ''),
                            NULLIF(BTRIM(a.catalog_number), '')
                        ) AS catalog_number,
                        sale.pressing_id,
                        owned.manual_purchase_price AS paid_amount,
                        owned.manual_purchase_currency AS paid_currency,
                        owned.manual_purchase_date AS paid_on,
                        owned.manual_delivered_on AS delivered_on,
                        owned.manual_purchase_notes AS billing_note,
                        COALESCE(
                            NULLIF(BTRIM(owned.manual_media_type), ''),
                            NULLIF(BTRIM(sale.effective_media_type), ''),
                            NULLIF(BTRIM(pressing.media_type), '')
                        ) AS media_type,
                        owned.manual_auction_format AS sale_type,
                        NULLIF(BTRIM(family.display_artist), '') AS artist_name,
                        NULLIF(BTRIM(family.display_title), '') AS album_title,
                        CASE
                            WHEN COALESCE(
                                owned.manual_catalog_number,
                                sale.effective_catalog_number,
                                ''
                            ) ~* '^(UPJY|UPCY|UPBH|UICY|UICZ|MHCL|PROT)[- ]?'
                            THEN pressing.release_year
                            ELSE LEAST(
                                pressing.release_year,
                                family.original_release_year
                            )
                        END AS release_year,
                        pressing.format_detail,
                        COALESCE(owned.manual_disc_count, pressing.disc_count)
                            AS disc_count,
                        owned.manual_condition_media,
                        owned.manual_condition_cover,
                        owned.manual_obi,
                        owned.manual_insert_present,
                        owned.manual_poster_present,
                        owned.manual_sealed,
                        owned.manual_completeness_notes,
                        owned.manual_collector_notes,
                        owned.manual_pressing_type,
                        owned.manual_verdict,
                        owned.manual_rental,
                        owned.manual_sticker,
                        owned.manual_region,
                        owned.manual_disc_count,
                        owned.manual_media_type,
                        sale.identity_status,
                        COALESCE(
                            NULLIF(BTRIM(sale.discogs_thumb_url), ''),
                            NULLIF(BTRIM(a.discogs_thumb_url), '')
                        ) AS discogs_thumb_url,
                        NULLIF(BTRIM(a.image_url), '') AS listing_image_url,
                        NULLIF(BTRIM(a.auction_url), '') AS auction_url,
                        0 AS shelf_rank
                    FROM warehouse.auction_collector owned
                    LEFT JOIN warehouse.auction_collector_effective sale
                      ON sale.marketplace::text = owned.marketplace::text
                     AND sale.listing_id::text = owned.listing_id::text
                    LEFT JOIN warehouse.auction a
                      ON a.marketplace::text = owned.marketplace::text
                     AND a.listing_id::text = owned.listing_id::text
                    LEFT JOIN warehouse.pressing_identity pressing
                      ON pressing.id = sale.pressing_id
                    LEFT JOIN warehouse.release_family family
                      ON family.id = pressing.release_family_id
                    WHERE owned.account_id = CAST(:account_id AS uuid)
                      AND owned.manual_purchased IS TRUE
                      AND lower(btrim(owned.marketplace::text)) IN (
                        'ebay', 'buyee', 'discogs', 'recordcity',
                        'facebook', 'log', 'typed'
                      )
                      AND NOT EXISTS (
                        SELECT 1
                        FROM warehouse.owned_copy oc
                        WHERE oc.account_id = owned.account_id
                          AND lower(btrim(oc.source)) =
                              lower(btrim(owned.marketplace::text))
                          AND oc.external_id::text = owned.listing_id::text
                      )
                    ) shelf
                    ORDER BY paid_on DESC NULLS LAST, listing_id
                    """
                ),
                {"account_id": account_id},
            ).mappings()
        )
    return [dict(row) for row in rows]



def _as_date(value: object) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text_value = str(value or "").strip()
    if not text_value or text_value.lower() in {"nat", "none", "nan"}:
        return None
    try:
        return date.fromisoformat(text_value[:10])
    except ValueError:
        return None


def _paid_usd_for_row(
    row: dict[str, Any],
    *,
    rate_cache: dict[tuple[str, str], Decimal | None],
) -> float | None:
    """Original paid amount converted to USD when a rate is available."""
    raw_amount = row.get("paid_amount")
    if raw_amount is None or raw_amount == "":
        return None
    try:
        amount = Decimal(str(raw_amount))
    except (InvalidOperation, TypeError, ValueError):
        return None
    currency = str(row.get("paid_currency") or "USD").strip().upper() or "USD"
    if currency == "USD":
        return float(amount)
    note = str(row.get("billing_note") or "")
    printed = bill_usd_rate(note)
    if printed is not None and printed[0] == currency:
        return float(to_usd(amount, printed[1]))
    paid_on = _as_date(row.get("paid_on")) or date.today()
    cache_key = (currency, paid_on.isoformat())
    if cache_key not in rate_cache:
        try:
            rate_cache[cache_key] = rate_on(currency, paid_on).rate
        except Exception:
            try:
                rate_cache[cache_key] = rate_on(
                    currency, date.today(), when="latest"
                ).rate
            except Exception:
                rate_cache[cache_key] = None
    rate = rate_cache[cache_key]
    if rate is None:
        return None
    return float(to_usd(amount, rate))


def _attach_paid_usd(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    cache: dict[tuple[str, str], Decimal | None] = {}
    out: list[dict[str, Any]] = []
    for row in rows:
        item = dict(row)
        item["paid_usd"] = _paid_usd_for_row(item, rate_cache=cache)
        out.append(item)
    return out


def _enrich_shelf_row(row: dict[str, Any]) -> dict[str, Any]:
    """Fill artist/catalog/media when Discogs family or manual fields are thin."""
    item = dict(row)
    title = item.get("title") or item.get("album_title")
    label = collection_artist_label(
        {
            "artist_name": item.get("artist_name"),
            "album_title": item.get("album_title") or item.get("title"),
            "listing_title": item.get("title"),
            "title": item.get("title"),
            "marketplace": item.get("marketplace"),
            "billing_note": item.get("billing_note"),
            "manual_completeness_notes": item.get("manual_completeness_notes"),
        }
    )
    if _row_is_multi_artist(item) or label == "Multi-artist":
        item["artist_name"] = "Multi-artist"
    elif label and label.casefold() != "unknown":
        # Title-known Momoe/Teresa/Anita beats a Discogs composer primary.
        item["artist_name"] = label
    if not str(item.get("catalog_number") or "").strip():
        hint = catalog_token(title=str(title or "") or None)
        if hint:
            item["catalog_number"] = hint
    # Review-style effective media: manual → stored → title / format_detail.
    manual_media = str(item.get("manual_media_type") or "").strip()
    stored_media = str(item.get("media_type") or "").strip()
    if manual_media:
        item["media_type"] = manual_media
        item["effective_media_type"] = manual_media
    elif stored_media:
        item["effective_media_type"] = stored_media
    else:
        guessed = purchase_media(str(title or ""), str(item.get("billing_note") or ""))
        if not guessed:
            detail = str(item.get("format_detail") or "").casefold()
            if "vinyl" in detail or detail.startswith("lp"):
                guessed = "LP"
            elif "7" in detail or "ep" in detail:
                guessed = "EP_7_INCH"
        if guessed:
            item["media_type"] = guessed
            item["effective_media_type"] = guessed
        else:
            item["effective_media_type"] = ""
    return item


def _filter_tracked_shelf(
    rows: list[dict[str, Any]],
    *,
    tracked_names: tuple[str, ...],
) -> list[dict[str, Any]]:
    enriched = [_enrich_shelf_row(row) for row in rows]
    if not tracked_names:
        return enriched
    kept: list[dict[str, Any]] = []
    for row in enriched:
        # VA / multi-artist Jerry comps stay visible for the artist graph.
        if _row_is_multi_artist(row) or collection_artist_label(row) == "Multi-artist":
            row = dict(row)
            row["artist_name"] = "Multi-artist"
            kept.append(row)
            continue
        market = str(row.get("marketplace") or "").casefold()
        seller = str(row.get("seller") or "").casefold()
        note = str(row.get("billing_note") or "").casefold()
        # Real purchase shops stay on the shelf even when Discogs aliases
        # have not filled artist_name yet (Gripsweat is never a shop).
        if (
            market in {"facebook", "discogs", "recordcity"}
            or "teresatengpage2004" in seller
            or "jerry facebook" in note
        ):
            if not str(row.get("artist_name") or "").strip():
                row = dict(row)
                row["artist_name"] = "Teresa Teng"
            kept.append(row)
            continue
        artist = row.get("artist_name")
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


def _attach_landed_costs(
    engine: Engine,
    account_id: str,
    rows: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Attach Streamlit Spend shipping / fees / landed USD onto shelf rows."""

    spend = {
        (
            str(row.get("marketplace") or "").casefold(),
            str(row.get("listing_id") or ""),
        ): row
        for row in enrich_spend_rows(load_shelf_spend_rows(engine, account_id))
    }
    out: list[dict[str, Any]] = []
    for row in rows:
        item = dict(row)
        hit = spend.get(
            (
                str(item.get("marketplace") or "").casefold(),
                str(item.get("listing_id") or ""),
            )
        )
        if hit is not None:
            item["shipping_usd"] = hit.get("shipping_amount_usd")
            item["fees_usd"] = hit.get("fee_amount_usd")
            item["tax_usd"] = hit.get("tax_amount_usd")
            item["landed_usd"] = hit.get("purchase_total_usd")
            item["shipping_domestic_usd"] = hit.get("shipping_domestic_usd")
            item["shipping_international_usd"] = hit.get(
                "shipping_international_usd"
            )
        out.append(item)
    return out


def load_shelf_rows(engine: Engine, account_id: str) -> dict[str, Any]:
    """Owned copies on the shelf for the React Collection page."""
    tracked = enabled_tracked_artist_names(engine, account_id=account_id)
    rows = _attach_landed_costs(
        engine,
        account_id,
        _attach_paid_usd(
            _filter_tracked_shelf(
                _shelf_query_rows(engine, account_id),
                tracked_names=tracked,
            )
        ),
    )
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
    lp = ep = cd = cassette = other = 0
    for row in enriched:
        item = _enrich_shelf_row(row)
        package = collection_package_label(item)
        media = str(
            item.get("effective_media_type")
            or item.get("manual_media_type")
            or item.get("media_type")
            or ""
        ).strip().upper()
        if package == "EP" or media in {"EP_7_INCH", "SINGLE_12_INCH", "12_INCH_SINGLE"}:
            ep += 1
        elif package == "CD" or media in {"CD", "CD_BOX_SET", "SHM_CD", "SACD", "BLU_SPEC_CD", "CD_SINGLE_8CM"}:
            cd += 1
        elif package == "Cassette" or media in {"CASSETTE", "CASSETTE_BOX_SET"}:
            cassette += 1
        elif (
            "LP" in package
            or package in {"Trifold", "Box set", "Single gatefold", "Double LP gatefold"}
            or media in {"LP", "LP_BOX_SET"}
        ):
            lp += 1
        else:
            other += 1
        year = item.get("release_year")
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
            "cd": cd,
            "cassette": cassette,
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
                    SELECT * FROM (
                    SELECT
                        owned.marketplace::text AS marketplace,
                        owned.listing_id::text AS listing_id,
                        owned.manual_purchased,
                        owned.manual_purchase_date,
                        owned.manual_purchase_price,
                        owned.manual_purchase_currency,
                        owned.manual_purchase_notes,
                        owned.manual_delivered_on,
                        owned.manual_collector_notes,
                        owned.manual_completeness_notes,
                        owned.manual_catalog_number,
                        owned.manual_media_type,
                        owned.manual_region,
                        owned.manual_disc_count,
                        owned.manual_pressing_type,
                        owned.manual_verdict,
                        owned.manual_condition_media,
                        owned.manual_condition_cover,
                        owned.manual_obi,
                        owned.manual_insert_present,
                        owned.manual_poster_present,
                        owned.manual_sealed,
                        owned.manual_rental,
                        owned.manual_sticker,
                        COALESCE(
                            NULLIF(BTRIM(sale.discogs_thumb_url), ''),
                            NULLIF(BTRIM(a.discogs_thumb_url), '')
                        ) AS discogs_thumb_url,
                        sale.identity_status,
                        sale.pressing_id,
                        sale.effective_catalog_number,
                        sale.effective_media_type,
                        sale.effective_region,
                        a.image_url AS listing_image_url,
                        a.auction_url,
                        a.seller,
                        COALESCE(
                            NULLIF(BTRIM(owned.manual_condition_media), ''),
                            NULLIF(BTRIM(sale.effective_condition_media), ''),
                            NULLIF(BTRIM(a.condition_media), '')
                        ) AS condition_text,
                        COALESCE(
                            NULLIF(BTRIM(owned.manual_catalog_number), ''),
                            NULLIF(BTRIM(sale.effective_catalog_number), ''),
                            NULLIF(BTRIM(a.catalog_number), '')
                        ) AS catalog_number,
                        COALESCE(
                            NULLIF(BTRIM(owned.manual_media_type), ''),
                            NULLIF(BTRIM(sale.effective_media_type), '')
                        ) AS media_type,
                        COALESCE(
                            NULLIF(BTRIM(family.display_artist), ''),
                            NULLIF(BTRIM(sale.effective_artist), ''),
                            NULLIF(BTRIM(a.artist), '')
                        ) AS artist,
                        COALESCE(
                            NULLIF(BTRIM(family.display_artist), ''),
                            NULLIF(BTRIM(sale.effective_artist), ''),
                            NULLIF(BTRIM(a.artist), '')
                        ) AS artist_name,
                        COALESCE(
                            NULLIF(BTRIM(sale.title), ''),
                            NULLIF(BTRIM(a.title), '')
                        ) AS title,
                        COALESCE(owned.manual_disc_count, pressing.disc_count)
                            AS disc_count
                    FROM warehouse.auction_collector owned
                    LEFT JOIN warehouse.auction_collector_effective sale
                      ON sale.marketplace::text = owned.marketplace::text
                     AND sale.listing_id::text = owned.listing_id::text
                    LEFT JOIN warehouse.auction a
                      ON a.marketplace::text = owned.marketplace::text
                     AND a.listing_id::text = owned.listing_id::text
                    LEFT JOIN warehouse.pressing_identity pressing
                      ON pressing.id = sale.pressing_id
                    LEFT JOIN warehouse.release_family family
                      ON family.id = pressing.release_family_id
                    WHERE owned.account_id = CAST(:account_id AS uuid)
                      AND COALESCE(owned.manual_purchased, false) = true
                      AND lower(btrim(owned.marketplace::text)) IN (
                        'ebay', 'buyee', 'discogs', 'recordcity',
                        'facebook', 'log', 'typed'
                      )

                    UNION ALL

                    -- Shop orders that never got a scraped auction row still need
                    -- to show in Purchased marks (eBay multi-item bulk lots).
                    SELECT
                        o.source AS marketplace,
                        o.external_id AS listing_id,
                        TRUE AS manual_purchased,
                        o.paid_on AS manual_purchase_date,
                        o.paid_amount AS manual_purchase_price,
                        o.paid_currency AS manual_purchase_currency,
                        o.billing_note AS manual_purchase_notes,
                        o.delivered_on AS manual_delivered_on,
                        NULL AS manual_collector_notes,
                        NULL AS manual_completeness_notes,
                        o.catalog_number AS manual_catalog_number,
                        o.media_type AS manual_media_type,
                        NULL AS manual_region,
                        NULL AS manual_disc_count,
                        NULL AS manual_pressing_type,
                        NULL AS manual_verdict,
                        NULL AS manual_condition_media,
                        NULL AS manual_condition_cover,
                        NULL AS manual_obi,
                        NULL AS manual_insert_present,
                        NULL AS manual_poster_present,
                        NULL AS manual_sealed,
                        NULL AS manual_rental,
                        NULL AS manual_sticker,
                        COALESCE(
                            NULLIF(BTRIM(sale.discogs_thumb_url), ''),
                            NULLIF(BTRIM(listing.discogs_thumb_url), '')
                        ) AS discogs_thumb_url,
                        sale.identity_status,
                        o.pressing_id,
                        sale.effective_catalog_number,
                        sale.effective_media_type,
                        sale.effective_region,
                        listing.image_url AS listing_image_url,
                        listing.auction_url,
                        o.seller,
                        NULL AS condition_text,
                        o.catalog_number,
                        o.media_type,
                        NULLIF(BTRIM(family.display_artist), '') AS artist,
                        NULLIF(BTRIM(family.display_artist), '') AS artist_name,
                        o.title,
                        pressing.disc_count
                    FROM warehouse.owned_copy o
                    LEFT JOIN warehouse.pressing_identity pressing
                      ON pressing.id = o.pressing_id
                    LEFT JOIN warehouse.release_family family
                      ON family.id = pressing.release_family_id
                    LEFT JOIN warehouse.auction_collector collector
                      ON collector.account_id = o.account_id
                     AND lower(btrim(collector.marketplace::text)) =
                         lower(btrim(o.source))
                     AND collector.listing_id::text = o.external_id::text
                    LEFT JOIN warehouse.auction_collector_effective sale
                      ON sale.marketplace::text = collector.marketplace::text
                     AND sale.listing_id::text = collector.listing_id::text
                    LEFT JOIN warehouse.auction listing
                      ON listing.marketplace::text = o.source::text
                     AND listing.listing_id::text = o.external_id::text
                    WHERE o.account_id = CAST(:account_id AS uuid)
                      AND lower(btrim(o.source)) IN (
                        'ebay', 'buyee', 'discogs', 'recordcity',
                        'facebook', 'log', 'typed'
                      )
                      AND collector.listing_id IS NULL
                    ) purchased_marks
                    ORDER BY
                      -- Need a Discogs pick first so unmatched copies are
                      -- obvious; incomplete inventory stubs still last.
                      (
                        pressing_id IS NULL
                        OR lower(COALESCE(identity_status, '')) IN (
                          'unmatched', 'unknown', 'new',
                          'needs_review', 'need_decision', 'review', 'ambiguous'
                        )
                      ) DESC,
                      (manual_purchase_date IS NULL) ASC,
                      (manual_purchase_price IS NULL) ASC,
                      CASE
                        WHEN lower(btrim(marketplace)) = 'log' THEN 1
                        ELSE 0
                      END ASC,
                      manual_purchase_date DESC NULLS LAST,
                      listing_id
                    LIMIT 500
                    """
                ),
                {"account_id": account_id},
            ).mappings()
        )
    purchased_raw = [{**dict(row), "queue": "purchased"} for row in purchased]
    for row in purchased_raw:
        # Same Multi-artist / title-known artist fill as the shelf chart.
        note = str(row.get("manual_purchase_notes") or row.get("billing_note") or "")
        label = collection_artist_label(
            {
                "artist_name": row.get("artist") or row.get("artist_name"),
                "album_title": row.get("title"),
                "listing_title": row.get("title"),
                "title": row.get("title"),
                "marketplace": row.get("marketplace"),
                "billing_note": note,
                "manual_completeness_notes": row.get("manual_completeness_notes"),
            }
        )
        if label and label.casefold() != "unknown":
            row["artist"] = label
            row["artist_name"] = label
    purchased_rows = [
        _jsonable(row) for row in _attach_purchase_mark_costs(purchased_raw)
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


def _attach_purchase_mark_costs(
    rows: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Ship / tax / fees / landed for Purchased marks (Streamlit spend parity).

    Enrich once for the whole batch so Frankfurter FX lookups share one cache
    (per-row enrich was ~N HTTP calls and made Acquisition cold-load multi-second).
    """

    spend_inputs: list[dict[str, Any]] = []
    prepared: list[dict[str, Any]] = []
    for row in rows:
        item = dict(row)
        note = str(
            item.get("manual_purchase_notes")
            or item.get("billing_note")
            or ""
        )
        paid = item.get("manual_purchase_price")
        if paid is None:
            paid = item.get("paid_amount")
        currency = (
            item.get("manual_purchase_currency")
            or item.get("paid_currency")
            or "USD"
        )
        paid_on = item.get("manual_purchase_date") or item.get("paid_on")
        item["paid_amount"] = paid
        item["paid_currency"] = currency
        item["paid_on"] = paid_on
        item["billing_note"] = note
        item["delivered_on"] = item.get("manual_delivered_on") or item.get(
            "delivered_on"
        )
        prepared.append(item)
        spend_inputs.append(
            {
                "marketplace": item.get("marketplace"),
                "listing_id": item.get("listing_id"),
                "paid_amount": paid,
                "paid_currency": currency,
                "paid_on": paid_on,
                "billing_note": note,
                "item_amount": paid,
            }
        )

    enriched_rows = enrich_spend_rows(spend_inputs) if spend_inputs else []
    out: list[dict[str, Any]] = []
    for item, enriched in zip(prepared, enriched_rows, strict=True):
        item["shipping_amount"] = enriched.get("shipping_amount")
        item["tax_amount"] = enriched.get("tax_amount")
        item["fee_amount"] = enriched.get("fee_amount")
        item["shipping_usd"] = enriched.get("shipping_amount_usd")
        item["tax_usd"] = enriched.get("tax_amount_usd")
        item["fees_usd"] = enriched.get("fee_amount_usd")
        item["landed_usd"] = enriched.get("purchase_total_usd")
        item["purchase_total_usd"] = enriched.get("purchase_total_usd")
        item["tax_included"] = enriched.get("tax_sales")
        out.append(item)
    return out




def match_shelf_discogs(
    engine: Engine,
    *,
    account_id: str,
    user_id: str,
) -> dict[str, Any]:
    """Run Discogs catalog matching for owned copies missing a pressing."""

    from auction_etl.services.discogs_client import DiscogsClient

    backfill = backfill_empty_log_facts_from_shop_owned(
        engine,
        account_id=account_id,
        user_id=user_id,
    )
    seeded = seed_inventory_alias_catalogs(
        engine,
        account_id=account_id,
        user_id=user_id,
    )
    linked = link_unique_local_pressings(
        engine,
        account_id=account_id,
        user_id=user_id,
    )
    rows = _filter_tracked_shelf(
        _shelf_query_rows(engine, account_id),
        tracked_names=enabled_tracked_artist_names(engine, account_id=account_id),
    )
    client = None
    try:
        # Short timeout — Match should not hang the collection page.
        client = DiscogsClient(timeout=3.0)
    except Exception:
        client = None
    stats = fill_same_catalog_identities(
        engine,
        account_id=account_id,
        user_id=user_id,
        rows=rows,
        client=client,
        search_missing=client is not None,
    )
    return {
        "ok": True,
        "stats": stats,
        "backfill": backfill,
        "seeded": seeded,
        "linked": linked,
        "note": (
            f"Discogs match: filled {backfill.get('filled', 0)} shop→log, "
            f"collapsed {backfill.get('collapsed_suffix_twins', 0)} twin(s), "
            f"seeded {seeded.get('seeded', 0)} catalog(s), "
            f"linked {linked.get('linked', 0)} pressing(s); "
            f"copied {stats.get('copied', 0)}, "
            f"searched {stats.get('searched', 0)}, "
            f"filled {stats.get('filled_search', 0)}."
        ),
    }


def patch_shelf_anatomy(
    engine: Engine,
    *,
    account_id: str,
    user_id: str,
    marketplace: str,
    listing_id: str,
    values: dict[str, Any],
) -> dict[str, Any]:
    """Write Review-style conditions / completeness onto one owned copy."""

    market = str(marketplace or "").strip()
    listing = str(listing_id or "").strip()
    if not market or not listing:
        return {"ok": False, "note": "Missing marketplace or listing id."}
    if not ensure_anatomy_copy(
        engine,
        account_id=account_id,
        user_id=user_id,
        marketplace=market,
        listing_id=listing,
    ):
        return {
            "ok": False,
            "written": 0,
            "marketplace": market,
            "listing_id": listing,
            "note": "Could not open this copy for editing.",
        }
    cleaned = dict(values)
    for date_key in ("manual_purchase_date", "manual_delivered_on"):
        if date_key not in cleaned:
            continue
        day = _as_date(cleaned.get(date_key))
        cleaned[date_key] = day
    if "manual_purchase_price" in cleaned:
        raw_price = cleaned.get("manual_purchase_price")
        if raw_price is None or str(raw_price).strip() == "":
            cleaned["manual_purchase_price"] = None
        else:
            try:
                cleaned["manual_purchase_price"] = Decimal(str(raw_price))
            except (InvalidOperation, TypeError, ValueError):
                cleaned.pop("manual_purchase_price", None)
    if "manual_purchase_currency" in cleaned:
        code = str(cleaned.get("manual_purchase_currency") or "").strip().upper()
        cleaned["manual_purchase_currency"] = code or None
    written = save_copy_anatomy(
        engine,
        account_id=account_id,
        user_id=user_id,
        marketplace=market,
        listing_id=listing,
        values=cleaned,
    )
    return {
        "ok": True,
        "written": int(written or 0),
        "marketplace": market,
        "listing_id": listing,
        "note": "Saved conditions." if written else "Nothing changed.",
    }


def apply_shelf_discogs(
    engine: Engine,
    *,
    account_id: str,
    user_id: str,
    marketplace: str,
    listing_id: str,
    release_id: int,
) -> dict[str, Any]:
    """Use this Discogs release on a shelf / purchased copy (Streamlit parity)."""

    market = str(marketplace or "").strip()
    listing = str(listing_id or "").strip()
    if not market or not listing:
        return {"ok": False, "note": "Missing marketplace or listing id."}
    if not ensure_anatomy_copy(
        engine,
        account_id=account_id,
        user_id=user_id,
        marketplace=market,
        listing_id=listing,
    ):
        return {
            "ok": False,
            "note": "Could not open this copy for Discogs fill.",
            "marketplace": market,
            "listing_id": listing,
        }
    applied = apply_release_choice(
        engine,
        marketplace=market,
        listing_id=listing,
        release_id=int(release_id),
    )
    values = anatomy_values_from_choice(applied)
    media = str(applied.get("media_type") or "").strip()
    if media:
        values["manual_media_type"] = media
    written = save_copy_anatomy(
        engine,
        account_id=account_id,
        user_id=user_id,
        marketplace=market,
        listing_id=listing,
        values=values,
    )
    propagate_catalog_identity_to_siblings(
        engine,
        account_id=account_id,
        user_id=user_id,
        marketplace=market,
        listing_id=listing,
        values=values,
        pressing_id=applied.get("pressing_id"),
        thumb_url=applied.get("discogs_thumb_url"),
    )
    return {
        "ok": True,
        "written": int(written or 0),
        "marketplace": market,
        "listing_id": listing,
        "applied": _jsonable(applied),
        "listing": _jsonable({**applied, **values}),
        "note": "Matched from Discogs.",
    }


_SPEND_MARKETS = frozenset({"ebay", "buyee", "recordcity", "discogs", "facebook"})


def _spend_period_series(
    rows: list[dict[str, Any]],
    *,
    grain: str = "month",
) -> list[dict[str, Any]]:
    """Period × cost-bucket totals for Spend line/bar charts (Streamlit parity)."""

    buckets = (
        ("Item", "item_amount_usd"),
        ("Shipping", "shipping_amount_usd"),
        ("Tax", "tax_amount_usd"),
        ("Fees", "fee_amount_usd"),
    )
    grain_key = str(grain or "month").strip().lower() or "month"
    totals: dict[tuple[str, str], Decimal] = defaultdict(lambda: Decimal("0"))
    labels: dict[str, str] = {}
    for row in rows:
        paid_on = _as_date(row.get("paid_on"))
        if paid_on is None:
            continue
        if grain_key == "year":
            key = f"{paid_on.year}"
            label = key
        elif grain_key == "week":
            monday = paid_on - timedelta(days=paid_on.weekday())
            key = monday.isoformat()
            label = f"Week of {monday.strftime('%b %-d, %Y')}"
        else:
            key = f"{paid_on.year:04d}-{paid_on.month:02d}"
            label = paid_on.strftime("%b %Y")
        labels[key] = label
        for bucket, field in buckets:
            try:
                amount = Decimal(str(row.get(field) or 0))
            except (InvalidOperation, TypeError, ValueError):
                amount = Decimal("0")
            if amount == 0:
                continue
            totals[(key, bucket)] += amount
    points: list[dict[str, Any]] = []
    for (key, bucket), amount in sorted(totals.items(), key=lambda item: item[0][0]):
        points.append(
            {
                "period_key": key,
                "period": labels.get(key, key),
                "bucket": bucket,
                "usd": float(amount),
            }
        )
    return points


def load_spend_rows(
    engine: Engine,
    account_id: str,
    *,
    grain: str = "month",
) -> dict[str, Any]:
    """Spend chart/table rows with USD buckets (Streamlit My collection parity)."""

    raw = load_shelf_spend_rows(engine, account_id)
    enriched = [
        row
        for row in enrich_spend_rows(raw)
        if str(row.get("marketplace") or "").casefold() in _SPEND_MARKETS
    ]
    rollups = cost_breakdown_by_marketplace(enriched)
    rows = [_jsonable(row) for row in enriched]
    return {
        "rows": rows,
        "total": len(rows),
        "rollups": _jsonable(rollups),
        "periods": _spend_period_series(enriched, grain=grain),
        "grain": grain,
    }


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



def import_manual_copy(
    account_id: str,
    *,
    where: str,
    catalog: str = "",
    title: str = "",
    paid: str | float | None = None,
    currency: str = "USD",
    paid_on: str | None = None,
) -> dict[str, Any]:
    """Queue one hand-typed copy (Facebook / private / Disc Union, etc.)."""
    day = _as_date(paid_on)
    amount: Decimal | None
    if paid is None or str(paid).strip() == "":
        amount = None
    else:
        try:
            amount = Decimal(str(paid))
        except (InvalidOperation, TypeError, ValueError):
            amount = None
    purchase = logged_purchase(
        where=where,
        catalog=catalog,
        title=title,
        paid=amount,
        currency=currency or "USD",
        paid_on=day,
    )
    if purchase is None:
        return {
            "ok": False,
            "added": 0,
            "pending": len(load_pending_purchases(account_id)),
            "note": "Type a catalog or a title.",
        }
    existing = load_pending_purchases(account_id)
    before = {str(getattr(row, "external_id", "") or "") for row in existing}
    merged = hold_import_purchases([purchase], existing)
    save_pending_purchases(account_id, merged, note="manual")
    after = {str(getattr(row, "external_id", "") or "") for row in merged}
    added = 1 if str(purchase.external_id) not in before else 0
    place = str(purchase.source or where or "Logged")
    return {
        "ok": True,
        "added": added,
        "pending": len(merged),
        "external_id": purchase.external_id,
        "source": place,
        "note": (
            f"Queued manual copy from {place}."
            if added
            else f"Already queued from {place}."
        ),
    }



def anatomy_values_from_purchase(purchase: ParsedPurchase) -> dict[str, Any]:
    """Map Discogs/order anatomy onto auction_collector manual_* fields."""

    values: dict[str, Any] = {}
    catalog = str(purchase.catalog_number or "").strip()
    if catalog:
        values["manual_catalog_number"] = catalog
    media = str(purchase.condition_media or "").strip()
    if media:
        values["manual_condition_media"] = media
    cover = str(purchase.condition_cover or "").strip()
    if cover:
        values["manual_condition_cover"] = cover
    if purchase.insert_present is not None:
        values["manual_insert_present"] = purchase.insert_present
    if purchase.poster_present is not None:
        values["manual_poster_present"] = purchase.poster_present
    if purchase.obi is not None:
        values["manual_obi"] = purchase.obi
    notes = str(purchase.completeness_notes or "").strip()
    artist = str(getattr(purchase, "artist_name", "") or "").strip()
    if artist.casefold() == "multi-artist":
        marker = "Multi-artist / VA compilation."
        notes = f"{marker} {notes}".strip() if notes else marker
    if notes:
        values["manual_completeness_notes"] = notes
    seller_notes = str(purchase.seller_notes or "").strip()
    if artist:
        seller_notes = f"Artist: {artist}\n{seller_notes}".strip()
    if seller_notes:
        values["manual_collector_notes"] = seller_notes[:2000]
    return values


def _apply_purchase_anatomy(
    engine: Engine,
    *,
    account_id: str,
    user_id: str,
    purchase: ParsedPurchase,
) -> None:
    """Promote owned_copy → collector and write Review-style conditions."""

    values = anatomy_values_from_purchase(purchase)
    if not values:
        return
    marketplace = str(purchase.source or "").strip().lower()
    listing_id = str(purchase.external_id or "").strip()
    if marketplace == "gripsweat":
        # Sold-comp scrape twin — land anatomy on eBay when we have an item id.
        marketplace = "ebay"
    if marketplace not in {
        "ebay",
        "buyee",
        "discogs",
        "recordcity",
        "facebook",
        "log",
        "typed",
    }:
        # Unknown shop still gets a typed collector stub under log.
        marketplace = "log" if marketplace else "discogs"
    if not listing_id:
        return
    save_copy_anatomy(
        engine,
        account_id=account_id,
        user_id=user_id,
        marketplace=marketplace,
        listing_id=listing_id,
        values=values,
    )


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
        pressings = [
            {
                "pressing_id": choice.pressing_id,
                "catalog_number": choice.catalog_number,
                "artist_name": choice.artist_name,
                "album_title": choice.album_title,
                "media_type": choice.media_type,
                "label": (
                    f"#{choice.pressing_id} · {choice.artist_name or '—'} · "
                    f"{choice.album_title or '—'} · {choice.catalog_number or '—'} · "
                    f"{choice.media_type or '—'}"
                ),
            }
            for choice in (match.pressings or ())
        ]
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
                    "catalog_number": purchase.catalog_number,
                    "paid_amount": purchase.paid_amount,
                    "paid_currency": purchase.paid_currency,
                    "paid_on": purchase.paid_on,
                    "delivered_on": purchase.delivered_on,
                    "seller": purchase.seller,
                    "condition_media": purchase.condition_media,
                    "condition_cover": purchase.condition_cover,
                    "insert_present": purchase.insert_present,
                    "poster_present": purchase.poster_present,
                    "obi": purchase.obi,
                    "completeness_notes": purchase.completeness_notes,
                    "seller_notes": purchase.seller_notes,
                    "pressings": pressings,
                }
            )
        )
    return {
        "rows": rows,
        "total": len(rows),
        "stats": counts,
        "pending": len(pending),
        "picks": [row for row in rows if row.get("status") == "pick"],
    }


def _incomplete_stub_by_catalog(
    engine: Engine,
    account_id: str,
) -> dict[str, tuple[str, str]]:
    """Folded catalog → unique incomplete purchased mark (market, listing)."""

    with engine.connect() as connection:
        rows = list(
            connection.execute(
                text(
                    """
                    SELECT marketplace::text AS marketplace,
                           listing_id::text AS listing_id,
                           COALESCE(
                               NULLIF(BTRIM(manual_catalog_number), ''),
                               NULLIF(BTRIM(auto_catalog_number), '')
                           ) AS catalog_number,
                           manual_purchase_date,
                           manual_purchase_price
                    FROM warehouse.auction_collector
                    WHERE account_id = CAST(:account_id AS uuid)
                      AND COALESCE(manual_purchased, false) = true
                      AND (
                        manual_purchase_date IS NULL
                        OR manual_purchase_price IS NULL
                      )
                    """
                ),
                {"account_id": account_id},
            ).mappings()
        )
        owned = list(
            connection.execute(
                text(
                    """
                    SELECT source AS marketplace,
                           external_id AS listing_id,
                           catalog_number,
                           paid_on AS manual_purchase_date,
                           paid_amount AS manual_purchase_price
                    FROM warehouse.owned_copy
                    WHERE account_id = CAST(:account_id AS uuid)
                      AND (paid_on IS NULL OR paid_amount IS NULL)
                    """
                ),
                {"account_id": account_id},
            ).mappings()
        )
    buckets: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for row in [*rows, *owned]:
        folded = fold_catalog(str(row.get("catalog_number") or ""))
        if not folded:
            continue
        market = str(row.get("marketplace") or "").strip()
        listing = str(row.get("listing_id") or "").strip()
        if not market or not listing:
            continue
        key = (market, listing)
        if key not in buckets[folded]:
            buckets[folded].append(key)
    return {
        folded: hits[0]
        for folded, hits in buckets.items()
        if len(hits) == 1
    }


def land_ready_pending(
    engine: Engine,
    *,
    account_id: str,
    user_id: str,
) -> dict[str, Any]:
    """Apply pending: fill blanks on matches, land ready/new, dismiss junk."""
    pending = load_pending_purchases(account_id)
    if not pending:
        return {
            "ok": True,
            "landed": 0,
            "owned": 0,
            "filled": 0,
            "dismissed": 0,
            "pending": 0,
            "note": "Pending queue is empty.",
        }
    matches = classify_purchases(engine, account_id, pending)
    incomplete_stubs = _incomplete_stub_by_catalog(engine, account_id)
    landed = 0
    owned = 0
    dismissed: set[str] = set()
    filled = 0
    junk = 0
    for match in matches:
        purchase = match.purchase
        external_id = str(purchase.external_id or "").strip()
        if match.status == "left_out":
            if external_id:
                dismissed.add(external_id)
                junk += 1
            continue
        if match.status in {"already", "backfill"}:
            wrote = fill_purchase_blanks_only(
                engine,
                account_id=account_id,
                purchase=purchase,
                marketplace=str(match.marketplace or purchase.source or ""),
                listing_id=str(match.listing_id or purchase.external_id or ""),
                user_id=user_id,
            )
            if wrote:
                filled += 1
            if external_id:
                dismissed.add(external_id)
            continue
        # new_copy with a single incomplete stub of the same catalog → fill blanks
        if match.status == "new_copy":
            folded = fold_catalog(str(purchase.catalog_number or ""))
            stub = incomplete_stubs.get(folded) if folded else None
            if stub is not None:
                wrote = fill_purchase_blanks_only(
                    engine,
                    account_id=account_id,
                    purchase=purchase,
                    marketplace=stub[0],
                    listing_id=stub[1],
                    user_id=user_id,
                )
                if wrote:
                    filled += 1
                if external_id:
                    dismissed.add(external_id)
                continue
        if match.status == "ready":
            marketplace = str(match.marketplace or "").strip()
            listing_id = str(match.listing_id or "").strip()
            if not marketplace or not listing_id:
                continue
            try:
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
            except PermissionError:
                # Matched a warehouse sale this account cannot see yet —
                # leave it pending instead of aborting the whole land pass.
                continue
            # Discogs/order grades land on the warehouse listing identity.
            values = anatomy_values_from_purchase(purchase)
            if values:
                save_copy_anatomy(
                    engine,
                    account_id=account_id,
                    user_id=user_id,
                    marketplace=marketplace,
                    listing_id=listing_id,
                    values=values,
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
        source = str(purchase.source or "").strip().lower()
        if not catalog_number and pressing_id is None:
            # eBay/Buyee bills with a listing id but no catalog still land as
            # purchased marks once visibility is ensured.
            if source in {"ebay", "buyee"} and external_id:
                try:
                    mark_listing_purchased(
                        engine,
                        account_id=account_id,
                        user_id=user_id,
                        marketplace=source,
                        listing_id=external_id,
                        paid_amount=purchase.paid_amount,
                        paid_currency=purchase.paid_currency or "USD",
                        paid_on=purchase.paid_on,
                        billing_note=purchase.billing_note or "",
                        title=purchase.title or "",
                        delivered_on=purchase.delivered_on,
                    )
                except PermissionError:
                    continue
                values = anatomy_values_from_purchase(purchase)
                if values:
                    save_copy_anatomy(
                        engine,
                        account_id=account_id,
                        user_id=user_id,
                        marketplace=source,
                        listing_id=external_id,
                        values=values,
                    )
                landed += 1
                dismissed.add(external_id)
                continue
            # Jerry Facebook / typed inventory rows often have title only.
            if not str(purchase.title or "").strip():
                continue
            if source not in {
                "facebook",
                "log",
                "discogs",
                "typed",
            }:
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
        _apply_purchase_anatomy(
            engine,
            account_id=account_id,
            user_id=user_id,
            purchase=purchase,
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
    # Do not run match_shelf_discogs here — it can hang on Discogs HTTP and
    # block Apply pending after the queue is already cleared. Use the shelf
    # "Match with Discogs" control when identity fill is wanted.
    return {
        "ok": True,
        "landed": landed,
        "owned": owned,
        "filled": filled,
        "backfilled": filled,
        "dismissed": len(dismissed),
        "junk": junk,
        "pending": len(remaining),
        "note": (
            f"Applied pending: filled {filled} blank(s)"
            + (f", landed {landed} purchased mark(s)" if landed else "")
            + (f", {owned} owned-copy row(s)" if owned else "")
            + (f", dismissed {junk} junk" if junk else "")
            + f". {len(remaining)} still pending (need catalog / Discogs pick)."
        ),
    }


def land_pick_pending(
    engine: Engine,
    *,
    account_id: str,
    external_id: str,
    pressing_id: int,
    user_id: str = "",
) -> dict[str, Any]:
    """Land one multi-pressing pick onto owned_copy with the chosen pressing."""
    needle = str(external_id or "").strip()
    if not needle:
        return {"ok": False, "pending": len(load_pending_purchases(account_id)), "note": "Missing id."}
    pending = load_pending_purchases(account_id)
    purchase = next(
        (
            row
            for row in pending
            if str(getattr(row, "external_id", "") or "").strip() == needle
        ),
        None,
    )
    if purchase is None:
        return {
            "ok": False,
            "pending": len(pending),
            "note": f"Pending purchase {needle} was not found.",
        }
    matches = classify_purchases(engine, account_id, [purchase])
    match = matches[0] if matches else None
    if match is None or match.status != "pick":
        return {
            "ok": False,
            "pending": len(pending),
            "note": "That row is not a multi-pressing pick anymore — classify again.",
        }
    choice = next(
        (item for item in (match.pressings or ()) if int(item.pressing_id) == int(pressing_id)),
        None,
    )
    if choice is None:
        return {
            "ok": False,
            "pending": len(pending),
            "note": f"Pressing {pressing_id} is not a choice for this purchase.",
        }
    catalog_number = (
        str(choice.catalog_number or "").strip()
        or str(purchase.catalog_number or "").strip()
    )
    save_owned_copy(
        engine,
        account_id=account_id,
        purchase=purchase,
        catalog_number=catalog_number,
        pressing_id=int(choice.pressing_id),
        paid_amount=purchase.paid_amount,
        paid_currency=purchase.paid_currency or "USD",
        paid_on=purchase.paid_on,
    )
    if user_id:
        _apply_purchase_anatomy(
            engine,
            account_id=account_id,
            user_id=user_id,
            purchase=purchase,
        )
    remaining = [
        row
        for row in pending
        if str(getattr(row, "external_id", "") or "").strip() != needle
    ]
    if remaining:
        save_pending_purchases(account_id, remaining)
    else:
        clear_pending_purchases(account_id)
    return {
        "ok": True,
        "pending": len(remaining),
        "pressing_id": int(choice.pressing_id),
        "note": f"Landed {needle} on pressing #{choice.pressing_id}.",
    }


def _apply_headed_shelf_backfill(
    engine: Engine,
    *,
    account_id: str,
    user_id: str,
    purchases: list[ParsedPurchase],
) -> dict[str, Any]:
    """Fill empty delivery/cost on already-owned copies and clear them from pending.

    Headed Sync eBay / Buyee re-reads order pages. Rows already on the shelf
    get COALESCE fills for empty paid_on / delivered_on / billing notes, then
    drop out of Pending confirm (nothing left to land). New ready / new_copy /
    pick rows stay queued for Classify + Land ready.
    """

    if not purchases:
        return {
            "backfilled": 0,
            "shelved": 0,
            "cleared": 0,
            "review": 0,
            "note": "",
        }
    matches = classify_purchases(engine, account_id, purchases)
    filled = 0
    clear_ids: set[str] = set()
    for match in matches:
        if match.status not in {"already", "backfill"}:
            continue
        wrote = fill_owned_purchase_facts(
            engine,
            account_id=account_id,
            purchase=match.purchase,
            marketplace=str(match.marketplace or match.purchase.source or ""),
            listing_id=str(match.listing_id or match.purchase.external_id or ""),
            user_id=user_id,
        )
        if wrote:
            filled += 1
        external_id = str(match.purchase.external_id or "").strip()
        if external_id:
            clear_ids.add(external_id)
    cleared = 0
    if clear_ids:
        pending = load_pending_purchases(account_id)
        remaining = [
            row
            for row in pending
            if str(getattr(row, "external_id", "") or "").strip() not in clear_ids
        ]
        cleared = max(0, len(pending) - len(remaining))
        if remaining:
            save_pending_purchases(account_id, remaining)
        else:
            clear_pending_purchases(account_id)
    return {
        "backfilled": filled,
        "shelved": filled,
        "cleared": cleared,
        "review": 0,
        "note": f"filled_empty_facts={filled};cleared_pending={cleared}",
    }


def import_headed_ebay(
    engine: Engine,
    account_id: str,
    *,
    user_id: str,
) -> dict[str, Any]:
    """Headed eBay history → pending queue, then fill empty facts on owned copies."""
    state = load_purchase_ingest_state(account_id)
    result = fetch_ebay_purchases_headed(state=state)
    purchases = list(result.parsed.purchases or ())
    if purchases:
        existing = load_pending_purchases(account_id)
        merged = hold_import_purchases(purchases, existing)
        save_pending_purchases(account_id, merged, note=result.note or "")
        save_purchase_ingest_state(account_id, state)
    filled = {"backfilled": 0, "shelved": 0, "review": 0, "note": ""}
    if purchases:
        filled = _apply_headed_shelf_backfill(
            engine,
            account_id=account_id,
            user_id=user_id,
            purchases=purchases,
        )
    note = result.note or (
        f"Queued {len(purchases)} eBay purchases."
        if purchases
        else "No eBay purchases to queue."
    )
    if filled.get("shelved") or filled.get("cleared"):
        note = (
            f"{note} Filled empty delivery/cost facts on "
            f"{filled.get('shelved') or 0} already-owned copy(ies)"
            f"; cleared {filled.get('cleared') or 0} overlap(s) from pending."
        )
    return {
        "ok": True,
        "source": "ebay",
        "added": len(purchases),
        "backfilled": filled.get("shelved") or 0,
        "cleared_pending": filled.get("cleared") or 0,
        "pending": len(load_pending_purchases(account_id)),
        "note": note,
    }


def import_headed_buyee(
    engine: Engine,
    account_id: str,
    *,
    user_id: str,
    force: bool = False,
) -> dict[str, Any]:
    """Headed Buyee packages → pending queue, then fill empty facts on owned copies."""
    state = load_purchase_ingest_state(account_id)
    result = fetch_buyee_packages_headed(state=state, force=force)
    purchases = list(result.parsed.purchases or ())
    if purchases:
        existing = load_pending_purchases(account_id)
        merged = hold_import_purchases(purchases, existing)
        save_pending_purchases(account_id, merged, note=result.note or "")
    if result.packages_fetched:
        updated = set(state.ingested_package_ids)
        updated.update(result.packages_fetched)
        state.ingested_package_ids = updated
        save_purchase_ingest_state(account_id, state)
    failed = list(result.packages_failed or ())
    filled = {"backfilled": 0, "shelved": 0, "review": 0, "note": ""}
    if purchases:
        filled = _apply_headed_shelf_backfill(
            engine,
            account_id=account_id,
            user_id=user_id,
            purchases=purchases,
        )
    note = result.note or (
        f"Queued {len(purchases)} Buyee purchases from "
        f"{len(result.packages_fetched)} package PDF(s)."
        if purchases
        else "No new Buyee package purchases to queue."
    )
    if failed:
        note = f"{note} Failed PDFs: {', '.join(failed)}."
    if filled.get("shelved") or filled.get("cleared"):
        note = (
            f"{note} Filled empty delivery/cost facts on "
            f"{filled.get('shelved') or 0} already-owned copy(ies)"
            f"; cleared {filled.get('cleared') or 0} overlap(s) from pending."
        )
    return {
        "ok": True,
        "source": "buyee",
        "added": len(purchases),
        "backfilled": filled.get("shelved") or 0,
        "cleared_pending": filled.get("cleared") or 0,
        "fetched_packages": len(result.packages_fetched or ()),
        "failed_packages": failed,
        "pending": len(load_pending_purchases(account_id)),
        "note": note,
    }
