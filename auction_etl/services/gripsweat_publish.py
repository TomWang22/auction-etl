"""Publish Gripsweat archive sales into Review (`warehouse.auction`).

Search/import lands rows in ``warehouse.gripsweat_sale``. Review marketplace
sales reads ``warehouse.auction`` (plus collector). Every refresh must promote
Gripsweat-only sales into auction rows so post-cutoff sales appear in Review
even when item keys were already known in ``gripsweat_sale``.
"""

from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.engine import Connection, Engine

from auction_etl.classifiers.media import classify_media_details, is_job_lot
from auction_etl.reporting.main_review_integration import (
    gripsweat_original_listing_id,
    parse_gripsweat_title,
)
from auction_etl.services.discogs_identity import catalog_token


def upsert_gripsweat_auctions_for_review(
    bind: Engine | Connection,
) -> dict[str, int]:
    """Insert/update Gripsweat sales as ``marketplace=gripsweat`` auction rows.

    Skips listing ids that already exist on eBay (Gripsweat is the archive
    twin; eBay keeps seller-facing identity). Returns insert/update counts.
    """

    if isinstance(bind, Engine):
        with bind.begin() as connection:
            return _upsert_gripsweat_auctions(connection)
    return _upsert_gripsweat_auctions(bind)


def _upsert_gripsweat_auctions(connection: Connection) -> dict[str, int]:
    ebay_ids = {
        str(listing_id)
        for listing_id in connection.execute(
            text(
                """
                SELECT listing_id
                FROM warehouse.auction
                WHERE marketplace = 'ebay'
                """
            )
        ).scalars()
    }
    existing_gripsweat = {
        str(listing_id)
        for listing_id in connection.execute(
            text(
                """
                SELECT listing_id
                FROM warehouse.auction
                WHERE marketplace = 'gripsweat'
                """
            )
        ).scalars()
    }
    inserted = 0
    updated = 0
    skipped = 0
    for sale in connection.execute(
        text(
            """
            SELECT
                original_listing_id,
                gripsweat_item_id,
                gripsweat_url,
                source_name,
                configured_artist,
                title,
                raw_text,
                sold_price,
                currency,
                sold_at,
                image_url,
                first_seen_at
            FROM warehouse.gripsweat_sale
            """
        )
    ).mappings():
        listing_id = (
            str(sale.get("original_listing_id") or "").strip()
            or gripsweat_original_listing_id(sale.get("gripsweat_url"))
            or str(sale.get("gripsweat_item_id") or "").strip()
        )
        if not listing_id or listing_id in ebay_ids:
            skipped += 1
            continue
        title = parse_gripsweat_title(sale.get("title"), sale.get("raw_text"))
        if not title:
            skipped += 1
            continue
        details = classify_media_details(title)
        token = catalog_token(title=title)
        result = connection.execute(
            text(
                """
                INSERT INTO warehouse.auction (
                    marketplace, listing_id, auction_url, seller, artist, title,
                    media_type, catalog_number, bulk_lot, image_url,
                    final_price, gross_price, currency, ended_at, closing_at,
                    opening_at, auction_format, identity_status, identity_source
                )
                VALUES (
                    'gripsweat', :listing_id, :auction_url, :seller, :artist,
                    :title, :media_type, :catalog_number,
                    CAST(:bulk_lot AS boolean), :image_url,
                    :final_price, :gross_price, :currency, :ended_at,
                    :closing_at, :opening_at, 'AUCTION', 'unmatched', 'listing'
                )
                ON CONFLICT ON CONSTRAINT uq_auction_marketplace_listing
                DO UPDATE SET
                    auction_url = COALESCE(
                        EXCLUDED.auction_url,
                        warehouse.auction.auction_url
                    ),
                    seller = COALESCE(
                        NULLIF(BTRIM(EXCLUDED.seller), ''),
                        warehouse.auction.seller
                    ),
                    artist = COALESCE(
                        NULLIF(BTRIM(EXCLUDED.artist), ''),
                        warehouse.auction.artist
                    ),
                    title = CASE
                        WHEN NULLIF(BTRIM(warehouse.auction.title), '')
                             IS NULL
                        THEN EXCLUDED.title
                        ELSE warehouse.auction.title
                    END,
                    media_type = COALESCE(
                        warehouse.auction.media_type,
                        EXCLUDED.media_type
                    ),
                    catalog_number = COALESCE(
                        NULLIF(BTRIM(warehouse.auction.catalog_number), ''),
                        EXCLUDED.catalog_number
                    ),
                    image_url = COALESCE(
                        warehouse.auction.image_url,
                        EXCLUDED.image_url
                    ),
                    final_price = COALESCE(
                        EXCLUDED.final_price,
                        warehouse.auction.final_price
                    ),
                    gross_price = COALESCE(
                        EXCLUDED.gross_price,
                        warehouse.auction.gross_price
                    ),
                    currency = COALESCE(
                        EXCLUDED.currency,
                        warehouse.auction.currency
                    ),
                    ended_at = CASE
                        WHEN EXCLUDED.ended_at IS NULL
                        THEN warehouse.auction.ended_at
                        WHEN warehouse.auction.ended_at IS NULL
                        THEN EXCLUDED.ended_at
                        WHEN EXCLUDED.ended_at > warehouse.auction.ended_at
                        THEN EXCLUDED.ended_at
                        ELSE warehouse.auction.ended_at
                    END,
                    closing_at = CASE
                        WHEN EXCLUDED.closing_at IS NULL
                        THEN warehouse.auction.closing_at
                        WHEN warehouse.auction.closing_at IS NULL
                        THEN EXCLUDED.closing_at
                        WHEN EXCLUDED.closing_at > warehouse.auction.closing_at
                        THEN EXCLUDED.closing_at
                        ELSE warehouse.auction.closing_at
                    END,
                    opening_at = COALESCE(
                        warehouse.auction.opening_at,
                        EXCLUDED.opening_at
                    )
                """
            ),
            {
                "listing_id": listing_id,
                "auction_url": sale.get("gripsweat_url"),
                "seller": sale.get("source_name"),
                "artist": sale.get("configured_artist"),
                "title": title,
                "media_type": details.format,
                "catalog_number": token,
                "bulk_lot": bool(details.bulk_lot or is_job_lot(title)),
                "image_url": sale.get("image_url"),
                "final_price": sale.get("sold_price"),
                "gross_price": sale.get("sold_price"),
                "currency": (
                    str(sale.get("currency") or "").strip().upper() or None
                ),
                "ended_at": sale.get("sold_at"),
                "closing_at": sale.get("sold_at"),
                "opening_at": sale.get("first_seen_at"),
            },
        )
        if int(result.rowcount or 0) <= 0:
            skipped += 1
            continue
        if listing_id in existing_gripsweat:
            updated += 1
        else:
            inserted += 1
            existing_gripsweat.add(listing_id)
    return {"inserted": inserted, "updated": updated, "skipped": skipped}
