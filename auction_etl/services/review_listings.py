"""Account-scoped review listing reads/writes for the React API.

Mirrors the Streamlit Review loader paths without importing Streamlit.
No schema changes — reads existing warehouse views only.
"""

from __future__ import annotations

import math
import re
from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.engine import Engine

from auction_etl.services.account_scope import account_transaction
from auction_etl.services.tracked_listing_scope import (
    enabled_tracked_artist_names,
    tracked_artist_sql_presence_clause,
)

_SAFE_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

# Grid payload only — full row available via load_review_listing detail.
LIST_GRID_COLUMNS = (
    "marketplace",
    "listing_id",
    "title",
    "artist",
    "seller",
    "auction_url",
    "image_url",
    "discogs_thumb_url",
    "identity_status",
    "auction_format",
    "opening_at",
    "ended_at",
    "created_at",
    "start_price_usd",
    "final_price_usd",
    "tax_usd",
    "gross_price_usd",
    "buyout_price_usd",
    "bid_count",
    "media_type",
    "catalog_number",
    "condition_media",
    "condition_cover",
    "pressing_id",
)

LISTING_COLUMNS = LIST_GRID_COLUMNS


def _quote_ident(name: str) -> str:
    if not _SAFE_IDENT.fullmatch(name):
        raise ValueError(f"Unsafe SQL identifier: {name!r}")
    return f'"{name}"'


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
    if isinstance(value, (bytes, memoryview)):
        return None
    return str(value)


def resolve_review_relation(engine: Engine) -> str:
    """Prefer auction_collector_review, then effective, then auction."""
    with engine.connect() as connection:
        review_view, effective_view = connection.execute(
            text(
                """
                SELECT
                    to_regclass('warehouse.auction_collector_review'),
                    to_regclass('warehouse.auction_collector_effective')
                """
            )
        ).one()
    if review_view:
        return "warehouse.auction_collector_review"
    if effective_view:
        return "warehouse.auction_collector_effective"
    return "warehouse.auction"


def relation_columns(
    engine: Engine,
    schema_name: str,
    relation_name: str,
) -> tuple[str, ...]:
    with engine.connect() as connection:
        rows = connection.execute(
            text(
                """
                SELECT column_name
                FROM information_schema.columns
                WHERE table_schema = :schema_name
                  AND table_name = :relation_name
                ORDER BY ordinal_position
                """
            ),
            {"schema_name": schema_name, "relation_name": relation_name},
        ).scalars()
        return tuple(rows)


def _tab_predicate(tab: str) -> str:
    """Extra WHERE fragments for Review tabs (best-effort on available cols)."""
    normalized = (tab or "recent").strip().lower()
    if normalized == "history":
        return " AND r.ended_at IS NOT NULL "
    if normalized == "pressing_groups":
        return """
          AND (
            r.pressing_id IS NOT NULL
            OR NULLIF(btrim(COALESCE(r.catalog_number::text, '')), '') IS NOT NULL
          )
        """
    if normalized == "data_status":
        # Listings with no collector verdict/notes yet (Streamlit "Data status" work queue).
        return """
          AND NOT EXISTS (
            SELECT 1
            FROM warehouse.auction_collector AS ac
            WHERE ac.marketplace = r.marketplace
              AND ac.listing_id = r.listing_id
              AND (
                ac.manual_verdict IS NOT NULL
                OR NULLIF(btrim(COALESCE(ac.manual_collector_notes, '')), '') IS NOT NULL
              )
          )
        """
    if normalized == "insights":
        return """
          AND COALESCE(r.final_price_usd, r.gross_price_usd, 0) > 0
        """
    # recent — prefer recently ended / ingested
    return ""


def _identity_pile_predicate(pile: str, review_cols: set[str]) -> str:
    """Filter by Streamlit-style identity pile using identity_status when present."""
    normalized = (pile or "all").strip().lower()
    if normalized in {"", "all"}:
        return ""
    if "identity_status" not in review_cols:
        return ""
    if normalized == "matched":
        return """
          AND lower(COALESCE(r.identity_status::text, '')) IN (
            'matched', 'filled_auto', 'filled_manual', 'confirmed'
          )
        """
    if normalized in {"need_decision", "need a decision", "decision"}:
        return """
          AND lower(COALESCE(r.identity_status::text, '')) IN (
            'need_decision', 'needs_decision', 'review', 'ambiguous'
          )
        """
    if normalized == "unmatched":
        return """
          AND (
            r.identity_status IS NULL
            OR btrim(COALESCE(r.identity_status::text, '')) = ''
            OR lower(COALESCE(r.identity_status::text, '')) IN (
              'unmatched', 'unknown', 'new'
            )
          )
        """
    if normalized in {"lots", "lot", "bulk"}:
        if "media_type" in review_cols:
            return """
              AND (
                lower(COALESCE(r.media_type::text, '')) LIKE '%lot%'
                OR lower(COALESCE(r.media_type::text, '')) LIKE '%bulk%'
              )
            """
        return ""
    return ""


_LOT_FORMAT_MEDIA = {
    "LP": "LP_BULK_LOT",
    "CD": "CD_BULK_LOT",
    "EP": "EP_BULK_LOT",
    "Cassette": "CASSETTE_BULK_LOT",
    "Magazine": "MAGAZINE_BULK_LOT",
    "Mixed": "MIXED_BULK_LOT",
}


def _extra_filter_sql(
    *,
    review_cols: set[str],
    params: dict[str, Any],
    seller: str = "",
    media_type: str = "",
    media_group: str = "",
    lot_format: str = "",
    sale_type: str = "",
    verdict: str = "",
    purchase: str = "",
    recent_only: bool = False,
    activity_from: str = "",
    activity_through: str = "",
    enable_price: bool = False,
    price_basis: str = "USD normalized total",
    min_price: float | None = None,
    max_price: float | None = None,
) -> str:
    """SQL fragments for Streamlit-like Review sidebar filters."""
    clauses: list[str] = []

    if seller.strip() and "seller" in review_cols:
        clauses.append(" AND COALESCE(r.seller, '') ILIKE :seller ")
        params["seller"] = f"%{seller.strip()}%"

    if media_type.strip() and media_type.strip().lower() != "all" and "media_type" in review_cols:
        media_value = media_type.strip()
        if media_value.upper() == "BULK_LOT":
            clauses.append(
                """
                  AND (
                    lower(COALESCE(r.media_type::text, '')) LIKE '%lot%'
                    OR lower(COALESCE(r.media_type::text, '')) LIKE '%bulk%'
                  )
                """
            )
        else:
            clauses.append(
                " AND lower(btrim(COALESCE(r.media_type::text, ''))) = lower(btrim(:media_type)) "
            )
            params["media_type"] = media_value

    group = (media_group or "").strip().lower()
    lot_sql = """
      (
        upper(btrim(COALESCE(r.media_type::text, ''))) LIKE '%LOT%'
        OR upper(btrim(COALESCE(r.media_type::text, ''))) LIKE '%BULK%'
      )
    """
    if "media_type" in review_cols and group and group not in {"", "everything"}:
        # Keep media chips aligned with Streamlit MEDIA_* sets.
        if group in {"all music", "all"}:
            clauses.append(
                f"""
                  AND NOT {lot_sql}
                  AND (
                    btrim(COALESCE(r.media_type::text, '')) = ''
                    OR upper(btrim(COALESCE(r.media_type::text, ''))) IN (
                      'LP', 'LP_BOX_SET', 'EP_7_INCH', 'SINGLE_12_INCH', '12_INCH_SINGLE',
                      'CD', 'CD_BOX_SET', 'CD_SINGLE_8CM', 'SHM_CD', 'SACD', 'BLU_SPEC_CD',
                      'CASSETTE', 'CASSETTE_BOX_SET', 'REEL_TO_REEL', 'MIXED_MEDIA', 'VINYL'
                    )
                  )
                """
            )
        elif group == "lp":
            clauses.append(
                f"""
                  AND NOT {lot_sql}
                  AND upper(btrim(COALESCE(r.media_type::text, ''))) IN (
                    'LP', 'LP_BOX_SET', 'SINGLE_12_INCH', '12_INCH_SINGLE'
                  )
                """
            )
        elif group == "cd":
            clauses.append(
                f"""
                  AND NOT {lot_sql}
                  AND upper(btrim(COALESCE(r.media_type::text, ''))) IN (
                    'CD', 'CD_BOX_SET', 'CD_SINGLE_8CM', 'SHM_CD', 'SACD', 'BLU_SPEC_CD'
                  )
                """
            )
        elif group == "cassette":
            clauses.append(
                f"""
                  AND NOT {lot_sql}
                  AND upper(btrim(COALESCE(r.media_type::text, ''))) IN (
                    'CASSETTE', 'CASSETTE_BOX_SET'
                  )
                """
            )
        elif group in {'7"', "7inch", "7-inch", "ep"}:
            clauses.append(
                f"""
                  AND NOT {lot_sql}
                  AND upper(btrim(COALESCE(r.media_type::text, ''))) IN (
                    'EP_7_INCH'
                  )
                """
            )
        elif group in {"lots", "lot"}:
            clauses.append(f" AND {lot_sql} ")
        elif group == "magazines":
            clauses.append(
                f"""
                  AND NOT {lot_sql}
                  AND upper(btrim(COALESCE(r.media_type::text, ''))) = 'MAGAZINE'
                """
            )

    lot_kind = (lot_format or "").strip()
    if lot_kind and lot_kind.lower() not in {"", "all"} and "media_type" in review_cols:
        bulk_media = _LOT_FORMAT_MEDIA.get(lot_kind)
        if bulk_media:
            clauses.append(
                " AND upper(btrim(COALESCE(r.media_type::text, ''))) = upper(:lot_format_media) "
            )
            params["lot_format_media"] = bulk_media
        elif "lot_format" in review_cols:
            clauses.append(
                " AND lower(btrim(COALESCE(r.lot_format::text, ''))) = lower(btrim(:lot_format)) "
            )
            params["lot_format"] = lot_kind

    if sale_type.strip() and sale_type.strip().lower() != "all":
        sale_col = None
        for candidate in ("sale_type", "auction_format", "listing_type"):
            if candidate in review_cols:
                sale_col = candidate
                break
        if sale_col is not None:
            clauses.append(
                f" AND lower(btrim(COALESCE(r.{_quote_ident(sale_col)}::text, ''))) = lower(btrim(:sale_type)) "
            )
            params["sale_type"] = sale_type.strip()

    if verdict.strip() and verdict.strip().lower() != "all":
        verdict_col = None
        for candidate in ("manual_verdict", "verdict", "review_status"):
            if candidate in review_cols:
                verdict_col = candidate
                break
        if verdict_col is not None:
            clauses.append(
                f" AND lower(btrim(COALESCE(r.{_quote_ident(verdict_col)}::text, ''))) = lower(btrim(:verdict)) "
            )
            params["verdict"] = verdict.strip()

    purchase_norm = purchase.strip().lower()
    if purchase_norm in {"in collection", "not in collection"}:
        for candidate in ("in_collection", "purchased", "is_purchased"):
            if candidate not in review_cols:
                continue
            if purchase_norm == "in collection":
                clauses.append(
                    f" AND COALESCE(r.{_quote_ident(candidate)}, FALSE) IS TRUE "
                )
            else:
                clauses.append(
                    f" AND COALESCE(r.{_quote_ident(candidate)}, FALSE) IS NOT TRUE "
                )
            break

    activity_col = None
    for candidate in ("ended_at", "created_at", "opening_at"):
        if candidate in review_cols:
            activity_col = candidate
            break
    if recent_only and activity_col is not None:
        clauses.append(
            f" AND r.{_quote_ident(activity_col)} >= (now() - INTERVAL '14 days') "
        )
    if activity_from.strip() and activity_col is not None:
        clauses.append(
            f" AND r.{_quote_ident(activity_col)}::date >= CAST(:activity_from AS date) "
        )
        params["activity_from"] = activity_from.strip()
    if activity_through.strip() and activity_col is not None:
        clauses.append(
            f" AND r.{_quote_ident(activity_col)}::date <= CAST(:activity_through AS date) "
        )
        params["activity_through"] = activity_through.strip()

    if enable_price:
        price_map = {
            "USD normalized total": "gross_price_usd",
            "Local total": "gross_price_local",
            "USD hammer before tax": "final_price_usd",
            "Local hammer before tax": "final_price_local",
        }
        price_col = price_map.get(price_basis, "gross_price_usd")
        if price_col not in review_cols:
            for fallback in (
                "gross_price_usd",
                "final_price_usd",
                "start_price_usd",
                "buyout_price_usd",
            ):
                if fallback in review_cols:
                    price_col = fallback
                    break
            else:
                price_col = ""
        if price_col:
            if min_price is not None:
                clauses.append(
                    f" AND COALESCE(r.{_quote_ident(price_col)}, 0) >= :min_price "
                )
                params["min_price"] = float(min_price)
            if max_price is not None:
                clauses.append(
                    f" AND COALESCE(r.{_quote_ident(price_col)}, 0) <= :max_price "
                )
                params["max_price"] = float(max_price)

    return "".join(clauses)


def load_review_listings(
    engine: Engine,
    *,
    account_id: str,
    limit: int = 100,
    offset: int = 0,
    tab: str = "recent",
    q: str = "",
    marketplace: str = "",
    identity_pile: str = "all",
    seller: str = "",
    media_type: str = "",
    media_group: str = "",
    lot_format: str = "",
    sale_type: str = "",
    verdict: str = "",
    purchase: str = "",
    recent_only: bool = False,
    activity_from: str = "",
    activity_through: str = "",
    enable_price: bool = False,
    price_basis: str = "USD normalized total",
    min_price: float | None = None,
    max_price: float | None = None,
) -> dict[str, Any]:
    """Paginated review rows visible to the account."""
    limit = max(1, min(int(limit), 500))
    offset = max(0, int(offset))
    relation = resolve_review_relation(engine)
    collector_columns = set(relation_columns(engine, "warehouse", "auction_collector"))
    if "account_id" not in collector_columns:
        raise RuntimeError(
            "Phase D account scoping is not installed for warehouse.auction_collector."
        )

    # Discover which grid columns exist on this relation (views differ).
    schema_name, relation_name = relation.split(".", 1)
    review_cols = set(relation_columns(engine, schema_name, relation_name))
    select_parts: list[str] = []
    for column_name in LIST_GRID_COLUMNS:
        if column_name in review_cols:
            select_parts.append(f"r.{_quote_ident(column_name)}")
    if not select_parts:
        select_parts = ["r.marketplace", "r.listing_id", "r.title"]
    select_sql = ",\n            ".join(select_parts)

    tracked_names = enabled_tracked_artist_names(engine, account_id=account_id)
    tracked_sql, tracked_params = tracked_artist_sql_presence_clause(tracked_names)

    search_sql = ""
    marketplace_sql = ""
    params: dict[str, Any] = {
        "account_id": account_id,
        "limit": limit,
        "offset": offset,
        **tracked_params,
    }
    if q.strip():
        seller_search = " OR COALESCE(r.seller, '') ILIKE :q " if "seller" in review_cols else ""
        search_sql = f"""
          AND (
            COALESCE(r.title, '') ILIKE :q
            OR COALESCE(r.artist, '') ILIKE :q
            OR COALESCE(r.catalog_number, '') ILIKE :q
            OR COALESCE(r.listing_id, '') ILIKE :q
            {seller_search}
          )
        """
        params["q"] = f"%{q.strip()}%"

    if marketplace.strip():
        marketplace_sql = """
          AND lower(btrim(COALESCE(r.marketplace::text, ''))) = lower(btrim(:marketplace))
        """
        params["marketplace"] = marketplace.strip()

    pile_sql = _identity_pile_predicate(identity_pile, review_cols)
    extra_sql = _extra_filter_sql(
        review_cols=review_cols,
        params=params,
        seller=seller,
        media_type=media_type,
        media_group=media_group,
        lot_format=lot_format,
        sale_type=sale_type,
        verdict=verdict,
        purchase=purchase,
        recent_only=recent_only,
        activity_from=activity_from,
        activity_through=activity_through,
        enable_price=enable_price,
        price_basis=price_basis,
        min_price=min_price,
        max_price=max_price,
    )
    tab_sql = _tab_predicate(tab)
    order_sql = "ORDER BY r.ended_at DESC NULLS LAST, r.listing_id DESC"

    count_sql = text(
        f"""
        SELECT COUNT(*)::bigint
        FROM {relation} AS r
        WHERE EXISTS (
            SELECT 1
            FROM account.auction_listing AS visible
            WHERE visible.account_id = CAST(:account_id AS uuid)
              AND visible.marketplace = r.marketplace
              AND visible.listing_id = r.listing_id
        )
          AND ({tracked_sql})
        {search_sql}
        {marketplace_sql}
        {pile_sql}
        {extra_sql}
        {tab_sql}
        """
    )
    data_sql = text(
        f"""
        SELECT
            {select_sql}
        FROM {relation} AS r
        WHERE EXISTS (
            SELECT 1
            FROM account.auction_listing AS visible
            WHERE visible.account_id = CAST(:account_id AS uuid)
              AND visible.marketplace = r.marketplace
              AND visible.listing_id = r.listing_id
        )
          AND ({tracked_sql})
        {search_sql}
        {marketplace_sql}
        {pile_sql}
        {extra_sql}
        {tab_sql}
        {order_sql}
        LIMIT :limit OFFSET :offset
        """
    )

    with engine.connect() as connection:
        total = int(connection.execute(count_sql, params).scalar_one())
        rows = [
            {key: _jsonable(value) for key, value in dict(row).items()}
            for row in connection.execute(data_sql, params).mappings()
        ]

    return {"rows": rows, "total": total, "limit": limit, "offset": offset}


def load_review_facets(
    engine: Engine,
    *,
    account_id: str,
    tab: str = "recent",
    q: str = "",
    marketplace: str = "",
    seller: str = "",
    sale_type: str = "",
    verdict: str = "",
    purchase: str = "",
    recent_only: bool = False,
    activity_from: str = "",
    activity_through: str = "",
    media_group: str = "Everything",
) -> dict[str, Any]:
    """Media-group and identity-pile counts for Streamlit-style breakdown cards."""
    media_groups = (
        "All music",
        "LP",
        "CD",
        "Cassette",
        '7"',
        "Lots",
        "Magazines",
        "Everything",
    )
    identity_piles = (
        "all",
        "matched",
        "need_decision",
        "unmatched",
        "lots",
    )
    lot_formats = ("All", "LP", "Cassette", "CD", "EP", "Magazine", "Mixed")

    media_counts: dict[str, int] = {}
    for group in media_groups:
        payload = load_review_listings(
            engine,
            account_id=account_id,
            limit=1,
            offset=0,
            tab=tab,
            q=q,
            marketplace=marketplace,
            seller=seller,
            media_group=group,
            sale_type=sale_type,
            verdict=verdict,
            purchase=purchase,
            recent_only=recent_only,
            activity_from=activity_from,
            activity_through=activity_through,
            identity_pile="all",
        )
        media_counts[group] = int(payload.get("total") or 0)

    # Identity piles respect the active media chip (Streamlit behavior).
    identity_counts: dict[str, int] = {}
    for pile in identity_piles:
        payload = load_review_listings(
            engine,
            account_id=account_id,
            limit=1,
            offset=0,
            tab=tab,
            q=q,
            marketplace=marketplace,
            seller=seller,
            media_group=media_group or "Everything",
            sale_type=sale_type,
            verdict=verdict,
            purchase=purchase,
            recent_only=recent_only,
            activity_from=activity_from,
            activity_through=activity_through,
            identity_pile=pile,
        )
        identity_counts[pile] = int(payload.get("total") or 0)

    lot_format_counts: dict[str, int] = {}
    if (media_group or "").strip().lower() in {"lots", "lot"}:
        for kind in lot_formats:
            payload = load_review_listings(
                engine,
                account_id=account_id,
                limit=1,
                offset=0,
                tab=tab,
                q=q,
                marketplace=marketplace,
                seller=seller,
                media_group="Lots",
                lot_format="" if kind == "All" else kind,
                sale_type=sale_type,
                verdict=verdict,
                purchase=purchase,
                recent_only=recent_only,
                activity_from=activity_from,
                activity_through=activity_through,
                identity_pile="lots",
            )
            lot_format_counts[kind] = int(payload.get("total") or 0)

    return {
        "media_groups": media_counts,
        "identity_piles": identity_counts,
        "lot_formats": lot_format_counts,
    }


def load_review_listing(
    engine: Engine,
    *,
    account_id: str,
    marketplace: str,
    listing_id: str,
) -> dict[str, Any] | None:
    """One listing detail row, or None if not visible."""
    result = load_review_listings(
        engine,
        account_id=account_id,
        limit=1,
        offset=0,
        tab="recent",
        q=listing_id,
    )
    for row in result["rows"]:
        if (
            str(row.get("marketplace") or "").casefold() == marketplace.casefold()
            and str(row.get("listing_id") or "") == listing_id
        ):
            return row
    # Exact fetch without search noise
    relation = resolve_review_relation(engine)
    with engine.connect() as connection:
        row = connection.execute(
            text(
                f"""
                SELECT r.*
                FROM {relation} AS r
                WHERE lower(btrim(r.marketplace)) = lower(btrim(:marketplace))
                  AND r.listing_id = :listing_id
                  AND EXISTS (
                    SELECT 1 FROM account.auction_listing v
                    WHERE v.account_id = CAST(:account_id AS uuid)
                      AND v.marketplace = r.marketplace
                      AND v.listing_id = r.listing_id
                  )
                LIMIT 1
                """
            ),
            {
                "account_id": account_id,
                "marketplace": marketplace,
                "listing_id": listing_id,
            },
        ).mappings().first()
    if row is None:
        return None
    return {key: _jsonable(value) for key, value in dict(row).items()}


def save_collector_overrides(
    engine: Engine,
    *,
    account_id: str,
    user_id: str,
    marketplace: str,
    listing_id: str,
    values: dict[str, Any],
) -> dict[str, Any]:
    """Upsert collector override columns for one visible listing."""
    columns = set(relation_columns(engine, "warehouse", "auction_collector"))
    if "account_id" not in columns:
        raise RuntimeError(
            "Phase D account scoping is not installed for warehouse.auction_collector."
        )

    normalized: dict[str, Any] = {}
    for key, value in values.items():
        name = key[10:] if key.startswith("collector_") else key
        normalized[name] = value

    write_aliases = {
        "in_collection": "manual_purchased",
        "purchase_date": "manual_purchase_date",
        "purchase_price": "manual_purchase_price",
        "purchase_currency": "manual_purchase_currency",
    }
    for source_name, dest_name in write_aliases.items():
        if source_name in normalized and dest_name in columns:
            normalized.setdefault(dest_name, normalized[source_name])

    allowed = {
        column: value
        for column, value in normalized.items()
        if column in columns
        and column not in {"account_id", "marketplace", "listing_id"}
    }

    with account_transaction(
        engine,
        account_id=account_id,
        user_id=user_id,
    ) as connection:
        visible = connection.execute(
            text(
                """
                SELECT 1
                FROM account.auction_listing
                WHERE account_id = CAST(:account_id AS uuid)
                  AND lower(btrim(marketplace)) = lower(btrim(:marketplace))
                  AND listing_id = :listing_id
                """
            ),
            {
                "account_id": account_id,
                "marketplace": marketplace,
                "listing_id": listing_id,
            },
        ).scalar_one_or_none()
        if visible is None:
            raise PermissionError(
                "The selected listing is not visible to this account."
            )

        connection.execute(
            text(
                """
                INSERT INTO warehouse.auction_collector (
                    account_id, marketplace, listing_id
                )
                VALUES (
                    CAST(:account_id AS uuid),
                    CAST(:marketplace AS character varying),
                    CAST(:listing_id AS character varying)
                )
                ON CONFLICT (account_id, marketplace, listing_id)
                WHERE account_id IS NOT NULL
                DO NOTHING
                """
            ),
            {
                "account_id": account_id,
                "marketplace": marketplace,
                "listing_id": listing_id,
            },
        )

        if allowed:
            assignments = ", ".join(
                f"{_quote_ident(column)} = :{column}" for column in allowed
            )
            connection.execute(
                text(
                    f"""
                    UPDATE warehouse.auction_collector
                    SET {assignments}
                    WHERE account_id = CAST(:account_id AS uuid)
                      AND marketplace = CAST(:marketplace AS character varying)
                      AND listing_id = CAST(:listing_id AS character varying)
                    """
                ),
                {
                    "account_id": account_id,
                    "marketplace": marketplace,
                    "listing_id": listing_id,
                    **allowed,
                },
            )

    detail = load_review_listing(
        engine,
        account_id=account_id,
        marketplace=marketplace,
        listing_id=listing_id,
    )
    return detail or {"marketplace": marketplace, "listing_id": listing_id, **allowed}
