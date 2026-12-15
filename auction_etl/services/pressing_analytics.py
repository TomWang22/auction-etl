"""Completed-sale analytics for exact catalog / pressing (React API).

SQL mirrors app/pages/2_Pressing_Analytics.py without Streamlit/pandas.
"""

from __future__ import annotations

import math
from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.engine import Engine

COMPLETED_SALE_PREDICATE = (
    "sale.gross_price IS NOT NULL",
    """NOT (
        COALESCE(sale.auction_format, '') IN (
            'AUCTION',
            'AUCTION_WITH_BUYOUT'
        )
        AND COALESCE(sale.bid_count, -1) = 0
    )""",
)

ANALYTICS_MEDIA_SQL = """
CASE
    WHEN COALESCE(sale.effective_media_type, '') IN ('Vinyl', 'VINYL')
     AND sale.media_type IN (
        'EP_7_INCH',
        'SINGLE_12_INCH',
        'LP',
        'CD',
        'CASSETTE',
        'SACD',
        'DVD',
        'CD_BOX_SET',
        'LP_BOX_SET'
     )
    THEN sale.media_type
    WHEN COALESCE(sale.effective_media_type, '') IN ('Vinyl', 'VINYL')
    THEN 'LP'
    WHEN UPPER(BTRIM(COALESCE(
        sale.effective_media_type,
        sale.media_type,
        ''
    ))) = 'CASSETTE'
    THEN 'CASSETTE'
    ELSE COALESCE(
        NULLIF(BTRIM(sale.effective_media_type), ''),
        NULLIF(BTRIM(sale.media_type), ''),
        'UNKNOWN'
    )
END
"""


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
    return str(value)


def _sale_type_label(auction_format: object) -> str:
    key = str(auction_format or "").strip().upper()
    if key in {"FIXED_PRICE_OBO", "OBO", "BEST_OFFER"}:
        return "Best Offer"
    if key == "FIXED_PRICE":
        return "Buy It Now"
    if key in {"AUCTION", "AUCTION_WITH_BUYOUT"}:
        return "Auction"
    return "Sale"


def load_catalog_options(
    engine: Engine,
    *,
    search: str = "",
    limit: int = 200,
) -> list[dict[str, Any]]:
    """Exact pressing choices with completed-sale coverage."""
    conditions = [
        "sale.effective_catalog_number IS NOT NULL",
        "BTRIM(sale.effective_catalog_number) <> ''",
        *COMPLETED_SALE_PREDICATE,
    ]
    parameters: dict[str, Any] = {"limit": max(1, min(int(limit), 1000))}
    cleaned = search.strip()
    if cleaned:
        conditions.append(
            """
            (
                sale.effective_catalog_number ILIKE :search
                OR sale.title ILIKE :search
                OR sale.seller ILIKE :search
                OR family.display_title ILIKE :search
                OR family.display_artist ILIKE :search
                OR sale.effective_artist ILIKE :search
            )
            """
        )
        parameters["search"] = f"%{cleaned}%"
    where_clause = "\nAND ".join(conditions)
    sql = text(
        f"""
        SELECT
            sale.effective_catalog_number AS catalog_number,
            {ANALYTICS_MEDIA_SQL} AS media_type,
            COALESCE(
                LEAST(
                    MIN(pressing.release_year) FILTER (
                        WHERE pressing.release_year BETWEEN 1950 AND 2015
                    ),
                    MIN(family.original_release_year) FILTER (
                        WHERE family.original_release_year BETWEEN 1950 AND 2015
                    )
                ),
                MIN(pressing.release_year) FILTER (
                    WHERE pressing.release_year BETWEEN 1950 AND 2030
                ),
                MIN(family.original_release_year) FILTER (
                    WHERE family.original_release_year BETWEEN 1950 AND 2030
                )
            ) AS release_year,
            STRING_AGG(
                DISTINCT sale.marketplace,
                ', ' ORDER BY sale.marketplace
            ) AS marketplaces,
            (ARRAY_AGG(family.display_artist) FILTER (
                WHERE family.display_artist IS NOT NULL
                  AND BTRIM(family.display_artist) <> ''
            ))[1] AS artist_name,
            (ARRAY_AGG(family.display_title) FILTER (
                WHERE family.display_title IS NOT NULL
                  AND BTRIM(family.display_title) <> ''
            ))[1] AS album_title,
            COALESCE(
                (ARRAY_AGG(sale.discogs_thumb_url) FILTER (
                    WHERE sale.discogs_thumb_url IS NOT NULL
                      AND BTRIM(sale.discogs_thumb_url) <> ''
                ))[1],
                (ARRAY_AGG(sale.image_url) FILTER (
                    WHERE sale.image_url IS NOT NULL
                      AND BTRIM(sale.image_url) <> ''
                ))[1]
            ) AS cover_url,
            COUNT(*) AS sale_count,
            COUNT(DISTINCT sale.marketplace) AS marketplace_count,
            MIN(sale.gross_price_usd) AS minimum_price,
            PERCENTILE_CONT(0.5)
                WITHIN GROUP (ORDER BY sale.gross_price_usd)
                AS median_price,
            AVG(sale.gross_price_usd) AS average_price,
            MAX(sale.gross_price_usd) AS maximum_price
        FROM warehouse.auction_collector_effective sale
        LEFT JOIN warehouse.pressing_identity pressing
            ON pressing.id = sale.pressing_id
        LEFT JOIN warehouse.release_family family
            ON family.id = pressing.release_family_id
        WHERE {where_clause}
        GROUP BY
            sale.effective_catalog_number,
            {ANALYTICS_MEDIA_SQL}
        ORDER BY
            release_year ASC NULLS LAST,
            sale.effective_catalog_number
        LIMIT :limit
        """
    )
    with engine.connect() as connection:
        rows = connection.execute(sql, parameters).mappings().all()
    return [{key: _jsonable(value) for key, value in dict(row).items()} for row in rows]


def load_sales_for_catalog(
    engine: Engine,
    *,
    catalog_number: str,
    media_type: str | None = None,
    limit: int = 500,
) -> list[dict[str, Any]]:
    """Completed comparable sales for one catalog (+ optional media)."""
    conditions = [
        "sale.effective_catalog_number = :catalog_number",
        *COMPLETED_SALE_PREDICATE,
        "COALESCE(sale.effective_bulk_lot, false) = false",
    ]
    parameters: dict[str, Any] = {
        "catalog_number": catalog_number,
        "limit": max(1, min(int(limit), 2000)),
    }
    if media_type and media_type.strip():
        conditions.append(f"({ANALYTICS_MEDIA_SQL}) = :media_type")
        parameters["media_type"] = media_type.strip()
    where_clause = "\nAND ".join(conditions)
    sql = text(
        f"""
        SELECT
            sale.marketplace,
            sale.listing_id,
            COALESCE(sale.ended_at, sale.closing_at) AS ended_at,
            sale.seller,
            sale.title,
            sale.auction_url,
            sale.auction_format,
            sale.effective_catalog_number AS catalog_number,
            COALESCE(
                family.display_artist,
                sale.effective_artist
            ) AS artist_name,
            family.display_title AS album_title,
            COALESCE(
                NULLIF(BTRIM(sale.discogs_thumb_url), ''),
                NULLIF(BTRIM(sale.image_url), '')
            ) AS cover_url,
            {ANALYTICS_MEDIA_SQL} AS media_type,
            sale.effective_region AS region,
            sale.gross_price,
            sale.gross_price_usd,
            sale.currency,
            sale.bid_count,
            sale.effective_condition_media AS media_condition,
            sale.effective_condition_cover AS cover_condition
        FROM warehouse.auction_collector_effective sale
        LEFT JOIN warehouse.pressing_identity pressing
            ON pressing.id = sale.pressing_id
        LEFT JOIN warehouse.release_family family
            ON family.id = pressing.release_family_id
        WHERE {where_clause}
        ORDER BY
            sale.ended_at DESC NULLS LAST,
            sale.id DESC
        LIMIT :limit
        """
    )
    with engine.connect() as connection:
        rows = connection.execute(sql, parameters).mappings().all()
    out: list[dict[str, Any]] = []
    for row in rows:
        item = {key: _jsonable(value) for key, value in dict(row).items()}
        item["sale_type"] = _sale_type_label(item.get("auction_format"))
        out.append(item)
    return out
