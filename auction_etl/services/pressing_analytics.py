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

# Discogs often files 7" / singles as bare "Vinyl". Prefer the listing's
# classified media_type, then title cues — never force unknown Vinyl to LP.
ANALYTICS_MEDIA_SQL = """
CASE
    -- Title cues beat a mistaken LP when Discogs only said Vinyl.
    WHEN COALESCE(sale.effective_media_type, '') IN ('Vinyl', 'VINYL')
     AND (
        sale.title ILIKE '%7"%'
        OR sale.title ILIKE '%7''%'
        OR sale.title ILIKE '%7 inch%'
        OR sale.title ILIKE '%7inch%'
        OR sale.title ILIKE '%7インチ%'
        OR sale.title ILIKE '%シングル%'
        OR sale.title ~* '(^|[^A-Za-z])EP([^A-Za-z]|$)'
     )
    THEN 'EP_7_INCH'
    WHEN COALESCE(sale.effective_media_type, '') IN ('Vinyl', 'VINYL')
     AND (
        sale.title ILIKE '%12"%'
        OR sale.title ILIKE '%12 inch%'
        OR sale.title ILIKE '%12inch%'
        OR sale.title ILIKE '%12インチ%'
        OR sale.title ILIKE '%maxi%'
     )
    THEN 'SINGLE_12_INCH'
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
        'LP_BOX_SET',
        'EP',
        '7_INCH',
        '12_INCH',
        '12_INCH_SINGLE'
     )
    THEN CASE sale.media_type
        WHEN 'EP' THEN 'EP_7_INCH'
        WHEN '7_INCH' THEN 'EP_7_INCH'
        WHEN '12_INCH' THEN 'SINGLE_12_INCH'
        WHEN '12_INCH_SINGLE' THEN 'SINGLE_12_INCH'
        ELSE sale.media_type
    END
    WHEN COALESCE(sale.effective_media_type, '') IN ('Vinyl', 'VINYL')
    THEN COALESCE(NULLIF(BTRIM(sale.media_type), ''), 'VINYL')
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


# Prefer specific formats when a catalog has mixed Vinyl/LP/7" labels.
_MEDIA_RANK_SQL = """
CASE {media}
    WHEN 'EP_7_INCH' THEN 0
    WHEN 'SINGLE_12_INCH' THEN 1
    WHEN 'LP' THEN 2
    WHEN 'CD' THEN 3
    WHEN 'CASSETTE' THEN 4
    WHEN 'SACD' THEN 5
    WHEN 'DVD' THEN 6
    WHEN 'CD_BOX_SET' THEN 7
    WHEN 'LP_BOX_SET' THEN 8
    WHEN 'CASSETTE_BOX_SET' THEN 9
    WHEN 'VINYL' THEN 80
    WHEN 'UNKNOWN' THEN 90
    ELSE 50
END
""".format(
    media="media_type"
)

# Universal/MHCL-style catalogs are modern represses — never sort them under
# the original-era family year (UPJY-9092 is not a 1975 pressing).
_MODERN_REISSUE_CATALOG_SQL = (
    r"^(UPJY|UPCY|UPBH|UICY|UICZ|MHCL|PROT)[- ]?"
)

# Fold spaces/hyphens so MRM 1002 and MRM-1002 share one pressing row.
_CATALOG_FOLD_EXPR = (
    "regexp_replace(upper(btrim(sale.effective_catalog_number)), "
    "'[^A-Z0-9]', '', 'g')"
)
_CATALOG_FOLD_PARAM = (
    "regexp_replace(upper(btrim(CAST(:catalog_number AS text))), "
    "'[^A-Z0-9]', '', 'g')"
)

# Pressing Discogs year first; original family year only when this is not a
# modern-reissue catalog and no pressing year is stored.
_RELEASE_YEAR_SQL = f"""
COALESCE(
    MODE() WITHIN GROUP (
        ORDER BY tagged.release_year
    ) FILTER (
        WHERE tagged.release_year BETWEEN 1950 AND 2030
    ),
    MIN(tagged.release_year) FILTER (
        WHERE tagged.release_year BETWEEN 1950 AND 2030
    ),
    MIN(tagged.original_release_year) FILTER (
        WHERE tagged.original_release_year BETWEEN 1950 AND 2030
          AND tagged.catalog_fold !~* '{_MODERN_REISSUE_CATALOG_SQL}'
    )
)
"""


def load_catalog_options(
    engine: Engine,
    *,
    search: str = "",
    limit: int = 200,
) -> list[dict[str, Any]]:
    """One row per catalog/matrix number with completed-sale coverage.

    Media type is the modal resolved format for that catalog (ties break toward
    the more specific vinyl size). Sales that disagree on LP vs 7\" no longer
    split into duplicate pressings. Spaced and hyphenated catnos fold together
    (MRM 1002 ≡ MRM-1002).
    """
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
        WITH tagged AS (
            SELECT
                sale.effective_catalog_number AS catalog_number_raw,
                {_CATALOG_FOLD_EXPR} AS catalog_fold,
                ({ANALYTICS_MEDIA_SQL}) AS media_type,
                sale.marketplace,
                sale.seller,
                sale.gross_price_usd,
                sale.discogs_thumb_url,
                sale.image_url,
                pressing.release_year,
                family.original_release_year,
                family.display_artist,
                family.display_title
            FROM warehouse.auction_collector_effective sale
            LEFT JOIN warehouse.pressing_identity pressing
                ON pressing.id = sale.pressing_id
            LEFT JOIN warehouse.release_family family
                ON family.id = pressing.release_family_id
            WHERE {where_clause}
        ),
        media_rank AS (
            SELECT
                catalog_fold,
                media_type,
                COUNT(*) AS media_sales,
                {_MEDIA_RANK_SQL} AS specificity
            FROM tagged
            GROUP BY catalog_fold, media_type
        ),
        canonical AS (
            SELECT DISTINCT ON (catalog_fold)
                catalog_fold,
                media_type
            FROM media_rank
            ORDER BY
                catalog_fold,
                media_sales DESC,
                specificity ASC,
                media_type ASC
        )
        SELECT
            COALESCE(
                MODE() WITHIN GROUP (
                    ORDER BY tagged.catalog_number_raw
                ) FILTER (
                    WHERE tagged.catalog_number_raw ~ '-'
                ),
                MODE() WITHIN GROUP (
                    ORDER BY tagged.catalog_number_raw
                ),
                MIN(tagged.catalog_number_raw)
            ) AS catalog_number,
            canonical.media_type,
            {_RELEASE_YEAR_SQL} AS release_year,
            STRING_AGG(
                DISTINCT tagged.marketplace,
                ', ' ORDER BY tagged.marketplace
            ) AS marketplaces,
            (ARRAY_AGG(tagged.display_artist) FILTER (
                WHERE tagged.display_artist IS NOT NULL
                  AND BTRIM(tagged.display_artist) <> ''
            ))[1] AS artist_name,
            (ARRAY_AGG(tagged.display_title) FILTER (
                WHERE tagged.display_title IS NOT NULL
                  AND BTRIM(tagged.display_title) <> ''
            ))[1] AS album_title,
            COALESCE(
                (ARRAY_AGG(tagged.discogs_thumb_url) FILTER (
                    WHERE tagged.discogs_thumb_url IS NOT NULL
                      AND BTRIM(tagged.discogs_thumb_url) <> ''
                ))[1],
                (ARRAY_AGG(tagged.image_url) FILTER (
                    WHERE tagged.image_url IS NOT NULL
                      AND BTRIM(tagged.image_url) <> ''
                ))[1]
            ) AS cover_url,
            COUNT(*) AS sale_count,
            COUNT(DISTINCT tagged.marketplace) AS marketplace_count,
            COUNT(DISTINCT NULLIF(BTRIM(tagged.seller), '')) AS seller_count,
            MIN(tagged.gross_price_usd) AS minimum_price,
            PERCENTILE_CONT(0.5)
                WITHIN GROUP (ORDER BY tagged.gross_price_usd)
                AS median_price,
            AVG(tagged.gross_price_usd) AS average_price,
            MAX(tagged.gross_price_usd) AS maximum_price
        FROM tagged
        INNER JOIN canonical
            ON canonical.catalog_fold = tagged.catalog_fold
        GROUP BY
            tagged.catalog_fold,
            canonical.media_type
        ORDER BY
            release_year ASC NULLS LAST,
            catalog_number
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
    account_id: str | UUID | None = None,
    limit: int = 500,
) -> list[dict[str, Any]]:
    """Completed comparable sales for one catalog/matrix number.

    ``media_type`` is display metadata only — sales are not split by LP vs 7\"
    for the same catalog. The optional filter is ignored so one pressing shows
    every completed sale for that matrix.

    When ``account_id`` is set, purchased marks for this account overlay
    ``purchase_price`` / ``purchase_currency`` on the matching listing (same
    as Streamlit Pressing Analytics Bought vs Market). Purchased = owned:
    the point is still that market sale, with the collector's paid amount.
    """
    del media_type  # kept for API compatibility; catalog identity is the key
    conditions = [
        f"{_CATALOG_FOLD_EXPR} = {_CATALOG_FOLD_PARAM}",
        *COMPLETED_SALE_PREDICATE,
        "COALESCE(sale.effective_bulk_lot, false) = false",
    ]
    parameters: dict[str, Any] = {
        "catalog_number": catalog_number,
        "limit": max(1, min(int(limit), 2000)),
    }
    where_clause = "\nAND ".join(conditions)
    if account_id:
        parameters["account_id"] = str(account_id)
        sql = text(
            f"""
            SELECT
                sale.marketplace,
                sale.listing_id,
                sale.opening_at,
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
                sale.fx_rate_to_usd,
                sale.bid_count,
                sale.effective_condition_media AS media_condition,
                sale.effective_condition_cover AS cover_condition,
                paid.manual_purchase_price AS purchase_price,
                paid.manual_purchase_currency AS purchase_currency,
                paid.manual_purchase_date AS purchase_date,
                CASE
                    WHEN paid.manual_purchase_price IS NOT NULL
                     AND paid.manual_purchase_price > 0
                    THEN 'Bought'
                    ELSE 'Market'
                END AS ownership
            FROM warehouse.auction_collector_effective sale
            LEFT JOIN warehouse.pressing_identity pressing
                ON pressing.id = sale.pressing_id
            LEFT JOIN warehouse.release_family family
                ON family.id = pressing.release_family_id
            LEFT JOIN LATERAL (
                SELECT
                    owned.manual_purchase_price,
                    owned.manual_purchase_currency,
                    owned.manual_purchase_date
                FROM warehouse.auction_collector owned
                WHERE owned.account_id = CAST(:account_id AS uuid)
                  AND owned.marketplace::text = sale.marketplace::text
                  AND owned.listing_id::text = sale.listing_id::text
                  AND owned.manual_purchased IS TRUE
                  AND owned.manual_purchase_price IS NOT NULL
                ORDER BY owned.purchase_updated_at DESC NULLS LAST
                LIMIT 1
            ) paid ON TRUE
            WHERE {where_clause}
            ORDER BY
                sale.ended_at DESC NULLS LAST,
                sale.id DESC
            LIMIT :limit
            """
        )
    else:
        sql = text(
            f"""
            SELECT
                sale.marketplace,
                sale.listing_id,
                sale.opening_at,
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
                sale.fx_rate_to_usd,
                sale.bid_count,
                sale.effective_condition_media AS media_condition,
                sale.effective_condition_cover AS cover_condition,
                NULL::numeric AS purchase_price,
                NULL::text AS purchase_currency,
                NULL::date AS purchase_date,
                'Market' AS ownership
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
        # Purchased (= owned) copies often lack gross_price on the listing row,
        # so they never enter completed-sale comparables. Still surface them on
        # the price history as Bought points using purchase date + paid amount.
        owned_extra: list[Any] = []
        if account_id:
            seen = {
                (str(row.get("marketplace") or ""), str(row.get("listing_id") or ""))
                for row in rows
            }
            owned_sql = text(
                f"""
                SELECT
                    owned.marketplace::text AS marketplace,
                    owned.listing_id::text AS listing_id,
                    NULL::timestamptz AS opening_at,
                    COALESCE(
                        owned.manual_purchase_date::timestamptz,
                        sale.ended_at,
                        sale.closing_at
                    ) AS ended_at,
                    COALESCE(
                        NULLIF(BTRIM(a.seller), ''),
                        NULLIF(BTRIM(owned.marketplace::text), '')
                    ) AS seller,
                    COALESCE(
                        NULLIF(BTRIM(sale.title), ''),
                        NULLIF(BTRIM(a.title), ''),
                        owned.listing_id::text
                    ) AS title,
                    a.auction_url,
                    COALESCE(sale.auction_format, a.auction_format) AS auction_format,
                    COALESCE(
                        NULLIF(BTRIM(sale.effective_catalog_number), ''),
                        NULLIF(BTRIM(owned.manual_catalog_number), '')
                    ) AS catalog_number,
                    COALESCE(
                        family.display_artist,
                        sale.effective_artist,
                        a.artist
                    ) AS artist_name,
                    family.display_title AS album_title,
                    COALESCE(
                        NULLIF(BTRIM(sale.discogs_thumb_url), ''),
                        NULLIF(BTRIM(a.discogs_thumb_url), ''),
                        NULLIF(BTRIM(a.image_url), '')
                    ) AS cover_url,
                    COALESCE(
                        NULLIF(BTRIM(sale.effective_media_type), ''),
                        NULLIF(BTRIM(owned.manual_media_type), ''),
                        NULLIF(BTRIM(a.media_type), ''),
                        'UNKNOWN'
                    ) AS media_type,
                    COALESCE(sale.effective_region, owned.manual_region) AS region,
                    owned.manual_purchase_price AS gross_price,
                    CASE
                        WHEN upper(btrim(COALESCE(owned.manual_purchase_currency, 'USD')))
                             = 'USD'
                        THEN owned.manual_purchase_price
                        ELSE sale.gross_price_usd
                    END AS gross_price_usd,
                    COALESCE(
                        NULLIF(BTRIM(owned.manual_purchase_currency), ''),
                        'USD'
                    ) AS currency,
                    sale.fx_rate_to_usd,
                    sale.bid_count,
                    COALESCE(
                        NULLIF(BTRIM(owned.manual_condition_media), ''),
                        sale.effective_condition_media
                    ) AS media_condition,
                    COALESCE(
                        NULLIF(BTRIM(owned.manual_condition_cover), ''),
                        sale.effective_condition_cover
                    ) AS cover_condition,
                    owned.manual_purchase_price AS purchase_price,
                    owned.manual_purchase_currency AS purchase_currency,
                    owned.manual_purchase_date AS purchase_date,
                    'Bought' AS ownership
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
                  AND owned.manual_purchase_price IS NOT NULL
                  AND owned.manual_purchase_price > 0
                  AND (
                    regexp_replace(
                        upper(btrim(COALESCE(
                            sale.effective_catalog_number,
                            owned.manual_catalog_number,
                            ''
                        ))),
                        '[^A-Z0-9]', '', 'g'
                    ) = {_CATALOG_FOLD_PARAM}
                  )
                ORDER BY
                    owned.manual_purchase_date DESC NULLS LAST,
                    owned.listing_id
                LIMIT :limit
                """
            )
            for row in connection.execute(
                owned_sql,
                {
                    "account_id": str(account_id),
                    "catalog_number": catalog_number,
                    "limit": max(1, min(int(limit), 2000)),
                },
            ).mappings():
                key = (
                    str(row.get("marketplace") or ""),
                    str(row.get("listing_id") or ""),
                )
                if key in seen:
                    continue
                owned_extra.append(row)
                seen.add(key)
    out: list[dict[str, Any]] = []
    for row in list(rows) + list(owned_extra):
        item = {key: _jsonable(value) for key, value in dict(row).items()}
        item["sale_type"] = _sale_type_label(item.get("auction_format"))
        if not item.get("ownership"):
            item["ownership"] = "Market"
        out.append(item)
    return out
