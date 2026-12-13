"""HTTPS acquire + upsert for Yahoo Auctions closedsearch and フリマ sold."""

from __future__ import annotations

import time
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

import requests
from sqlalchemy import text
from sqlalchemy.engine import Engine

from auction_etl.parsers.yahoo_auction import (
    parse_closedsearch_html,
    parse_item_detail_html,
    usable_yahoo_seller_name,
)
from auction_etl.parsers.yahoo_fleamarket import (
    parse_item_detail_html as parse_fleamarket_item_detail_html,
    parse_sold_search_html,
)
from auction_etl.services.refresh_lookback import auction_ending_cutoff
from auction_etl.services.artist_tracking import (
    build_yahoo_auction_search_url,
    build_yahoo_fleamarket_search_url,
)

UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/120.0.0.0 Safari/537.36"
)

DEFAULT_AUCTION_PAUSE_S = 0.35
DEFAULT_FLEA_PAUSE_S = 0.8
DEFAULT_MAX_PAGES = 5

UPSERT = text(
    """
    INSERT INTO warehouse.auction (
        marketplace,
        listing_id,
        auction_url,
        seller,
        title,
        bid_count,
        start_price,
        final_price,
        tax_amount,
        currency,
        ended_at,
        closing_at,
        opening_at,
        gross_price,
        tax_rate,
        price_includes_tax,
        image_url
    )
    VALUES (
        :marketplace,
        :listing_id,
        :auction_url,
        :seller,
        :title,
        :bid_count,
        :start_price,
        :final_price,
        :tax_amount,
        :currency,
        :ended_at,
        :closing_at,
        :opening_at,
        :gross_price,
        :tax_rate,
        :price_includes_tax,
        :image_url
    )
    ON CONFLICT (marketplace, listing_id)
    DO UPDATE SET
        auction_url = EXCLUDED.auction_url,
        seller = CASE
          WHEN warehouse.auction.seller IS NOT NULL
           AND BTRIM(warehouse.auction.seller) <> ''
           AND (
             EXCLUDED.seller ~ '^[A-Za-z0-9]{16,}$'
             OR EXCLUDED.seller ~ '^p[0-9]+$'
           )
           AND warehouse.auction.seller !~ '^[A-Za-z0-9]{16,}$'
           AND warehouse.auction.seller !~ '^p[0-9]+$'
           AND warehouse.auction.seller !~ '^\\*+$'
          THEN warehouse.auction.seller
          ELSE COALESCE(
            NULLIF(BTRIM(EXCLUDED.seller), ''),
            warehouse.auction.seller
          )
        END,
        title = EXCLUDED.title,
        bid_count = COALESCE(EXCLUDED.bid_count, warehouse.auction.bid_count),
        start_price = COALESCE(EXCLUDED.start_price, warehouse.auction.start_price),
        final_price = EXCLUDED.final_price,
        tax_amount = EXCLUDED.tax_amount,
        currency = EXCLUDED.currency,
        ended_at = COALESCE(EXCLUDED.ended_at, warehouse.auction.ended_at),
        closing_at = COALESCE(EXCLUDED.closing_at, warehouse.auction.closing_at),
        opening_at = COALESCE(EXCLUDED.opening_at, warehouse.auction.opening_at),
        gross_price = EXCLUDED.gross_price,
        tax_rate = EXCLUDED.tax_rate,
        price_includes_tax = EXCLUDED.price_includes_tax,
        image_url = COALESCE(EXCLUDED.image_url, warehouse.auction.image_url)
    """
)

KNOWN_IDS_SQL = text(
    """
    SELECT listing_id, closing_at
    FROM warehouse.auction
    WHERE marketplace = :marketplace
      AND listing_id IS NOT NULL
      AND btrim(listing_id) <> ''
    """
)

AUCTION_IDS_SQL = text(
    """
    SELECT listing_id
    FROM warehouse.auction
    WHERE marketplace = 'yahoo_auction'
      AND listing_id IS NOT NULL
      AND btrim(listing_id) <> ''
    """
)

ENABLED_QUERIES_SQL = text(
    """
    SELECT DISTINCT
        COALESCE(
            NULLIF(btrim(marketplace.search_query), ''),
            NULLIF(btrim(artist.name), '')
        ) AS query
    FROM account.tracked_artist AS artist
    JOIN account.artist_marketplace AS marketplace
      ON marketplace.tracked_artist_id = artist.id
    WHERE artist.enabled IS TRUE
      AND marketplace.enabled IS TRUE
      AND marketplace.marketplace = :marketplace
    ORDER BY 1
    """
)


class YahooRateLimited(RuntimeError):
    """Raised when a Yahoo host returns HTTP 429/503."""


class YahooFetchError(RuntimeError):
    """Raised when a Yahoo fetch fails for a non-rate-limit reason."""


# PayPay flea item detail is sticky-429; bail after a short streak.
FLEA_SELLER_ENRICH_RATE_LIMIT_STOP = 3
AUCTION_SELLER_ENRICH_RATE_LIMIT_STOP = 8


def fetch_html(url: str, *, timeout: float = 45.0) -> str:
    """GET one Yahoo search/detail page over HTTPS.

    Uses connect+read timeouts so CLOSE_WAIT hangs cannot stall seller
    enrich drains the way bare ``urllib`` sometimes does on macOS.
    """

    connect_timeout = min(5.0, float(timeout))
    read_timeout = float(timeout)
    try:
        response = requests.get(
            url,
            headers={"User-Agent": UA},
            timeout=(connect_timeout, read_timeout),
            allow_redirects=True,
        )
    except requests.Timeout as exc:
        raise YahooFetchError(f"Timeout for {url}: {exc}") from exc
    except requests.RequestException as exc:
        raise YahooFetchError(f"URL error for {url}: {exc}") from exc

    if response.status_code in {429, 503}:
        retry_after = (
            response.headers.get("Retry-After")
            or response.headers.get("retry-after")
        )
        detail = f"HTTP {response.status_code} for {url}"
        if retry_after:
            detail = f"{detail} (Retry-After={retry_after})"
        raise YahooRateLimited(detail)
    if response.status_code >= 400:
        raise YahooFetchError(
            f"HTTP {response.status_code} for {url}"
        )
    return response.text


def _parse_time(value: Any) -> datetime | None:
    if not value:
        return None
    text_value = str(value).strip()
    if not text_value:
        return None
    try:
        return datetime.fromisoformat(text_value)
    except ValueError:
        return None


def _money(value: Any) -> Decimal | None:
    if value is None:
        return None
    return Decimal(str(value))


def row_params(item: dict[str, Any]) -> dict[str, Any]:
    """Map a parser card into warehouse.auction upsert parameters."""

    closing = _parse_time(item.get("closing_at"))
    opening = _parse_time(item.get("start_at") or item.get("open_at"))
    seller = usable_yahoo_seller_name(item.get("seller_name")) or (
        str(item.get("seller_id") or "").strip() or None
    )
    return {
        "marketplace": item["marketplace"],
        "listing_id": item["listing_id"],
        "auction_url": item.get("auction_url"),
        "seller": seller,
        "title": item.get("title"),
        "bid_count": item.get("bid_count"),
        "start_price": _money(item.get("start_price_jpy")),
        "final_price": _money(item.get("final_price_jpy")),
        "tax_amount": _money(item.get("tax_amount_jpy")),
        "currency": item.get("currency") or "JPY",
        "ended_at": closing,
        "closing_at": closing,
        "opening_at": opening,
        "gross_price": _money(item.get("gross_price_jpy")),
        "tax_rate": _money(item.get("tax_rate")),
        "price_includes_tax": item.get("price_includes_tax"),
        "image_url": item.get("image_url"),
    }


def upsert_items(engine: Engine, items: list[dict[str, Any]]) -> int:
    """Upsert parsed Yahoo JP cards into warehouse.auction."""

    if not items:
        return 0
    with engine.begin() as connection:
        for item in items:
            connection.execute(UPSERT, row_params(item))
    return len(items)


BACKFILL_YAHOO_SELLERS_FROM_BUYEE_SQL = text(
    """
    UPDATE warehouse.auction AS yahoo
    SET seller = BTRIM(buyee.seller)
    FROM warehouse.auction AS buyee
    WHERE yahoo.marketplace IN ('yahoo_auction', 'yahoo_fleamarket')
      AND buyee.marketplace = 'buyee'
      AND yahoo.listing_id = buyee.listing_id
      AND (
        yahoo.seller ~ '^[A-Za-z0-9]{16,}$'
        OR yahoo.seller ~ '^p[0-9]+$'
      )
      AND BTRIM(COALESCE(buyee.seller, '')) <> ''
      AND buyee.seller !~ '^[A-Za-z0-9]{16,}$'
      AND buyee.seller !~ '^p[0-9]+$'
      AND buyee.seller !~ '^\\*+$'
    """
)

BACKFILL_BUYEE_SELLERS_FROM_YAHOO_SQL = text(
    """
    UPDATE warehouse.auction AS buyee
    SET seller = BTRIM(yahoo.seller)
    FROM warehouse.auction AS yahoo
    WHERE buyee.marketplace = 'buyee'
      AND yahoo.marketplace IN ('yahoo_auction', 'yahoo_fleamarket')
      AND buyee.listing_id = yahoo.listing_id
      AND (
        buyee.seller IS NULL
        OR BTRIM(buyee.seller) = ''
        OR buyee.seller ~ '^[A-Za-z0-9]{16,}$'
        OR buyee.seller ~ '^p[0-9]+$'
      )
      AND BTRIM(COALESCE(yahoo.seller, '')) <> ''
      AND yahoo.seller !~ '^[A-Za-z0-9]{16,}$'
      AND yahoo.seller !~ '^p[0-9]+$'
      AND yahoo.seller !~ '^\\*+$'
    """
)


def backfill_yahoo_sellers_from_buyee(engine: Engine) -> int:
    """Replace opaque Yahoo seller ids with human Buyee seller names on overlap."""

    with engine.begin() as connection:
        result = connection.execute(BACKFILL_YAHOO_SELLERS_FROM_BUYEE_SQL)
        return int(result.rowcount or 0)


def backfill_buyee_sellers_from_yahoo(engine: Engine) -> int:
    """Copy recovered Yahoo usernames onto overlapping Buyee opaque rows."""

    with engine.begin() as connection:
        result = connection.execute(BACKFILL_BUYEE_SELLERS_FROM_YAHOO_SQL)
        return int(result.rowcount or 0)


CLEAR_FULLY_MASKED_YAHOO_SELLERS_SQL = text(
    """
    UPDATE warehouse.auction
    SET seller = NULL
    WHERE marketplace IN ('yahoo_auction', 'yahoo_fleamarket')
      AND seller IS NOT NULL
      AND seller ~ '^\\*+$'
    """
)

UPDATE_YAHOO_SELLER_NAME_SQL = text(
    """
    UPDATE warehouse.auction
    SET seller = :seller_name
    WHERE marketplace = :marketplace
      AND listing_id = :listing_id
      AND (
        seller IS NULL
        OR BTRIM(seller) = ''
        OR seller ~ '^[A-Za-z0-9]{16,}$'
        OR seller ~ '^p[0-9]+$'
        OR seller ~ '^\\*+$'
      )
    """
)

OPAQUE_YAHOO_SELLER_SAMPLE_SQL = text(
    """
    SELECT DISTINCT ON (seller)
        listing_id,
        seller,
        auction_url
    FROM warehouse.auction
    WHERE marketplace = :marketplace
      AND (
        seller ~ '^[A-Za-z0-9]{16,}$'
        OR seller ~ '^p[0-9]+$'
      )
      AND listing_id IS NOT NULL
      AND btrim(listing_id) <> ''
    ORDER BY seller, ended_at DESC NULLS LAST
    LIMIT :limit
    """
)

PROPAGATE_YAHOO_SELLER_BY_ID_SQL = text(
    """
    UPDATE warehouse.auction AS target
    SET seller = source.seller
    FROM warehouse.auction AS source
    WHERE target.marketplace = :marketplace
      AND source.marketplace = :marketplace
      AND target.listing_id <> source.listing_id
      AND target.seller = :opaque_id
      AND source.listing_id = :listing_id
      AND source.seller !~ '^[A-Za-z0-9]{16,}$'
      AND source.seller !~ '^p[0-9]+$'
      AND source.seller !~ '^\\*+$'
      AND BTRIM(COALESCE(source.seller, '')) <> ''
    """
)


def clear_masked_yahoo_sellers(engine: Engine) -> int:
    """Drop only fully masked ``********`` seller placeholders."""

    with engine.begin() as connection:
        result = connection.execute(CLEAR_FULLY_MASKED_YAHOO_SELLERS_SQL)
        return int(result.rowcount or 0)


def apply_yahoo_seller_name(
    engine: Engine,
    *,
    marketplace: str,
    listing_id: str,
    seller_name: str,
    opaque_id: str | None = None,
) -> int:
    """Write one recovered username onto a listing and matching opaque ids."""

    name = usable_yahoo_seller_name(seller_name)
    if not name:
        return 0
    lid = str(listing_id or "").strip()
    market = str(marketplace or "").strip()
    if not lid or market not in {"yahoo_auction", "yahoo_fleamarket"}:
        return 0
    changed = 0
    with engine.begin() as connection:
        result = connection.execute(
            UPDATE_YAHOO_SELLER_NAME_SQL,
            {
                "marketplace": market,
                "listing_id": lid,
                "seller_name": name,
            },
        )
        changed += int(result.rowcount or 0)
        if opaque_id:
            propagated = connection.execute(
                PROPAGATE_YAHOO_SELLER_BY_ID_SQL,
                {
                    "marketplace": market,
                    "listing_id": lid,
                    "opaque_id": str(opaque_id).strip(),
                },
            )
            changed += int(propagated.rowcount or 0)
    return changed


def apply_yahoo_auction_seller_name(
    engine: Engine,
    *,
    listing_id: str,
    seller_name: str,
    opaque_id: str | None = None,
) -> int:
    """Compat wrapper for auction seller-name writes."""

    return apply_yahoo_seller_name(
        engine,
        marketplace="yahoo_auction",
        listing_id=listing_id,
        seller_name=seller_name,
        opaque_id=opaque_id,
    )


def enrich_opaque_yahoo_sellers(
    engine: Engine,
    marketplace: str,
    *,
    limit: int = 40,
    pause_s: float = 0.35,
    exclude_sellers: set[str] | None = None,
) -> dict[str, Any]:
    """Fetch one detail page per opaque seller id and recover username."""

    if marketplace not in {"yahoo_auction", "yahoo_fleamarket"}:
        raise ValueError(f"Unsupported Yahoo marketplace: {marketplace}")
    excluded = {
        str(item).strip()
        for item in (exclude_sellers or set())
        if str(item).strip()
    }
    pull = max(1, int(limit)) + len(excluded)
    with engine.connect() as connection:
        candidates = connection.execute(
            OPAQUE_YAHOO_SELLER_SAMPLE_SQL,
            {"marketplace": marketplace, "limit": pull},
        ).mappings().all()
    rows = []
    for row in candidates:
        opaque_id = str(row["seller"] or "").strip()
        if not opaque_id or opaque_id in excluded:
            continue
        rows.append(row)
        if len(rows) >= max(1, int(limit)):
            break
    stats = _enrich_yahoo_seller_rows(
        engine,
        rows,
        marketplace=marketplace,
        pause_s=pause_s,
    )
    stats["marketplace"] = marketplace
    stats["opaque_sellers_remaining"] = _count_opaque_yahoo_sellers(
        engine,
        marketplace,
    )
    return stats


def enrich_opaque_yahoo_auction_sellers(
    engine: Engine,
    *,
    limit: int = 40,
    pause_s: float = 0.35,
    exclude_sellers: set[str] | None = None,
) -> dict[str, Any]:
    """Fetch one detail page per opaque auction seller id and recover username."""

    return enrich_opaque_yahoo_sellers(
        engine,
        "yahoo_auction",
        limit=limit,
        pause_s=pause_s,
        exclude_sellers=exclude_sellers,
    )


def _count_opaque_yahoo_sellers(engine: Engine, marketplace: str) -> int:
    with engine.connect() as connection:
        return int(
            connection.execute(
                text(
                    """
                    SELECT count(DISTINCT seller)
                    FROM warehouse.auction
                    WHERE marketplace = :marketplace
                      AND (
                        seller ~ '^[A-Za-z0-9]{16,}$'
                        OR seller ~ '^p[0-9]+$'
                      )
                    """
                ),
                {"marketplace": marketplace},
            ).scalar_one()
            or 0
        )


def _count_opaque_yahoo_auction_sellers(engine: Engine) -> int:
    return _count_opaque_yahoo_sellers(engine, "yahoo_auction")


def _opaque_yahoo_seller_rows(
    engine: Engine,
    marketplace: str,
    *,
    limit: int | None = None,
) -> list[dict[str, Any]]:
    """One newest listing row per still-opaque Yahoo seller id."""

    sql = """
        SELECT DISTINCT ON (seller)
            listing_id,
            seller,
            auction_url
        FROM warehouse.auction
        WHERE marketplace = :marketplace
          AND (
            seller ~ '^[A-Za-z0-9]{16,}$'
            OR seller ~ '^p[0-9]+$'
          )
          AND listing_id IS NOT NULL
          AND btrim(listing_id) <> ''
        ORDER BY seller, ended_at DESC NULLS LAST
    """
    params: dict[str, Any] = {"marketplace": marketplace}
    if limit is not None:
        sql += "\nLIMIT :limit"
        params["limit"] = max(1, int(limit))
    with engine.connect() as connection:
        return list(connection.execute(text(sql), params).mappings().all())


def enrich_all_opaque_yahoo_sellers(
    engine: Engine,
    marketplace: str,
    *,
    batch_size: int = 80,
    pause_s: float = 0.25,
    max_sellers: int | None = None,
) -> dict[str, Any]:
    """Fetch each opaque Yahoo seller once for one marketplace."""

    rows = _opaque_yahoo_seller_rows(engine, marketplace)
    if max_sellers is not None:
        rows = rows[: max(0, int(max_sellers))]
    started = len(rows)
    fetched = 0
    failed = 0
    no_name = 0
    names_applied = 0
    attempted: set[str] = set()
    stopped_early = False
    batches_run = 0
    chunk = max(1, int(batch_size))
    for offset in range(0, started, chunk):
        batch = rows[offset : offset + chunk]
        stats = _enrich_yahoo_seller_rows(
            engine,
            batch,
            marketplace=marketplace,
            pause_s=pause_s,
        )
        batches_run += 1
        fetched += int(stats.get("fetched") or 0)
        failed += int(stats.get("failed") or 0)
        no_name += int(stats.get("no_name") or 0)
        names_applied += int(stats.get("names_applied") or 0)
        attempted.update(stats.get("attempted_sellers") or [])
        if stats.get("stopped_early"):
            stopped_early = True
            break
    return {
        "marketplace": marketplace,
        "opaque_sellers_started": started,
        "opaque_sellers_remaining": _count_opaque_yahoo_sellers(
            engine,
            marketplace,
        ),
        "batches": batches_run,
        "fetched": fetched,
        "failed": failed,
        "no_name": no_name,
        "unique_sellers_attempted": len(attempted),
        "names_applied": names_applied,
        "stopped_early": stopped_early,
    }


def enrich_all_opaque_yahoo_auction_sellers(
    engine: Engine,
    *,
    batch_size: int = 80,
    pause_s: float = 0.25,
    max_sellers: int | None = None,
) -> dict[str, Any]:
    """Fetch each opaque Yahoo Auctions seller once until drained."""

    return enrich_all_opaque_yahoo_sellers(
        engine,
        "yahoo_auction",
        batch_size=batch_size,
        pause_s=pause_s,
        max_sellers=max_sellers,
    )


def enrich_all_opaque_yahoo_fleamarket_sellers(
    engine: Engine,
    *,
    batch_size: int = 80,
    pause_s: float = 0.25,
    max_sellers: int | None = None,
) -> dict[str, Any]:
    """Fetch each opaque Yahoo フリマ seller once until drained."""

    return enrich_all_opaque_yahoo_sellers(
        engine,
        "yahoo_fleamarket",
        batch_size=batch_size,
        pause_s=pause_s,
        max_sellers=max_sellers,
    )


def _enrich_yahoo_seller_rows(
    engine: Engine,
    rows: list[Any],
    *,
    marketplace: str,
    pause_s: float,
) -> dict[str, Any]:
    """Apply detail username recovery to an explicit seller-row list."""

    parse_detail = (
        parse_item_detail_html
        if marketplace == "yahoo_auction"
        else parse_fleamarket_item_detail_html
    )
    recovered = 0
    fetched = 0
    failed = 0
    no_name = 0
    consecutive_rate_limits = 0
    stopped_early = False
    attempted: set[str] = set()

    def _progress() -> None:
        done = fetched + failed
        if done and done % 10 == 0:
            print(
                f"yahoo_seller_enrich {marketplace}: "
                f"done={done}/{len(rows)} "
                f"fetched={fetched} failed={failed} "
                f"names={recovered}",
                flush=True,
            )

    for row in rows:
        listing_id = str(row["listing_id"] or "").strip()
        opaque_id = str(row["seller"] or "").strip() or None
        if opaque_id:
            attempted.add(opaque_id)
        default_url = (
            f"https://auctions.yahoo.co.jp/jp/auction/{listing_id}"
            if marketplace == "yahoo_auction"
            else f"https://paypayfleamarket.yahoo.co.jp/item/{listing_id}"
        )
        url = str(row["auction_url"] or "").strip() or default_url
        if not listing_id or not url:
            continue
        try:
            # Detail enrich should fail fast; search ingest keeps the
            # longer default timeout.
            html = fetch_html(url, timeout=12.0)
        except YahooRateLimited:
            failed += 1
            consecutive_rate_limits += 1
            # Exponential backoff up to two minutes while Yahoo throttles.
            sleep_s = min(
                120.0,
                max(pause_s, 5.0) * (2 ** min(consecutive_rate_limits, 4)),
            )
            print(
                f"yahoo_seller_enrich {marketplace}: rate-limited "
                f"sleep={sleep_s:.0f}s "
                f"done={fetched + failed}/{len(rows)}",
                flush=True,
            )
            _progress()
            stop_after = (
                FLEA_SELLER_ENRICH_RATE_LIMIT_STOP
                if marketplace == "yahoo_fleamarket"
                else AUCTION_SELLER_ENRICH_RATE_LIMIT_STOP
            )
            if consecutive_rate_limits >= stop_after:
                print(
                    f"yahoo_seller_enrich {marketplace}: "
                    "stopping early after repeated 429/503; "
                    "resume later for remaining opaque sellers",
                    flush=True,
                )
                stopped_early = True
                break
            time.sleep(sleep_s)
            continue
        except YahooFetchError:
            failed += 1
            consecutive_rate_limits = 0
            _progress()
            if pause_s > 0:
                time.sleep(pause_s)
            continue
        consecutive_rate_limits = 0
        fetched += 1
        detail = parse_detail(html)
        name = usable_yahoo_seller_name((detail or {}).get("seller_name"))
        detail_id = str((detail or {}).get("seller_id") or "").strip() or opaque_id
        if name:
            recovered += apply_yahoo_seller_name(
                engine,
                marketplace=marketplace,
                listing_id=listing_id,
                seller_name=name,
                opaque_id=detail_id,
            )
        else:
            no_name += 1
        _progress()
        if pause_s > 0:
            time.sleep(pause_s)
    return {
        "sampled": len(rows),
        "fetched": fetched,
        "failed": failed,
        "no_name": no_name,
        "attempted_sellers": sorted(attempted),
        "names_applied": recovered,
        "stopped_early": stopped_early,
    }


def load_known_listings(
    engine: Engine,
    marketplace: str,
) -> tuple[set[str], datetime | None]:
    """Return known listing ids and newest closing_at watermark."""

    with engine.connect() as connection:
        rows = connection.execute(
            KNOWN_IDS_SQL,
            {"marketplace": marketplace},
        ).mappings().all()

    known: set[str] = set()
    watermark: datetime | None = None
    for row in rows:
        listing_id = str(row["listing_id"] or "").strip()
        if listing_id:
            known.add(listing_id)
        closing = row.get("closing_at")
        if isinstance(closing, datetime):
            if closing.tzinfo is None:
                closing = closing.replace(tzinfo=timezone.utc)
            if watermark is None or closing > watermark:
                watermark = closing
    return known, watermark


def load_yahoo_auction_ids(engine: Engine) -> set[str]:
    """Return Yahoo Auctions listing ids already in the warehouse."""

    with engine.connect() as connection:
        rows = connection.execute(AUCTION_IDS_SQL).all()
    return {
        str(listing_id).strip()
        for (listing_id,) in rows
        if listing_id is not None and str(listing_id).strip()
    }


def page_is_fully_known(
    item_ids: list[str],
    known_ids: set[str],
) -> bool:
    """True when a nonempty page contains only already-stored identities."""

    return bool(item_ids) and all(item_id in known_ids for item_id in item_ids)


def page_is_all_older_or_equal(
    items: list[dict[str, Any]],
    watermark: datetime | None,
) -> bool:
    """True when every card closes at or before the warehouse watermark."""

    if watermark is None or not items:
        return False
    for item in items:
        closing = _parse_time(item.get("closing_at"))
        if closing is None:
            return False
        if closing.tzinfo is None:
            closing = closing.replace(tzinfo=watermark.tzinfo)
        if closing > watermark:
            return False
    return True


def page_is_at_or_before_lookback(
    items: list[dict[str, Any]],
    lookback_cutoff: datetime | None,
) -> bool:
    """True when every dated card closes at/before the daily lookback floor."""

    if lookback_cutoff is None or not items:
        return False
    cutoff = lookback_cutoff
    if cutoff.tzinfo is None:
        cutoff = cutoff.replace(tzinfo=timezone.utc)
    known = 0
    for item in items:
        closing = _parse_time(item.get("closing_at"))
        if closing is None:
            continue
        known += 1
        if closing.tzinfo is None:
            closing = closing.replace(tzinfo=cutoff.tzinfo)
        if closing > cutoff:
            return False
    return known > 0


def enabled_yahoo_queries(
    engine: Engine,
    marketplace: str,
) -> list[str]:
    """Return distinct enabled artist queries for one Yahoo marketplace."""

    with engine.connect() as connection:
        rows = connection.execute(
            ENABLED_QUERIES_SQL,
            {"marketplace": marketplace},
        ).all()
    queries: list[str] = []
    seen: set[str] = set()
    for (query,) in rows:
        normalized = " ".join(str(query or "").split())
        key = normalized.casefold()
        if not normalized or key in seen:
            continue
        seen.add(key)
        queries.append(normalized)
    return queries


def ingest_yahoo_auctions(
    engine: Engine,
    *,
    query: str,
    pages: int = DEFAULT_MAX_PAGES,
    page_size: int = 100,
    pause_s: float = DEFAULT_AUCTION_PAUSE_S,
    known_ids: set[str] | None = None,
    watermark: datetime | None = None,
    lookback_cutoff: datetime | None = None,
    stop_on_novelty: bool = True,
) -> dict[str, Any]:
    """Paginate closedsearch newest-first and upsert auction comps."""

    if known_ids is None:
        known_ids, loaded_watermark = load_known_listings(
            engine,
            "yahoo_auction",
        )
        if watermark is None:
            watermark = loaded_watermark
    elif watermark is None:
        _, watermark = load_known_listings(engine, "yahoo_auction")

    seen: set[str] = set()
    upserted = 0
    new_count = 0
    already_known = 0
    pages_fetched = 0
    total: int | None = None
    stopped_reason = "max_pages"
    rate_limited = False
    rate_limit_error: str | None = None

    try:
        for page_index in range(max(1, pages)):
            start = 1 + page_index * page_size
            url = build_yahoo_auction_search_url(
                query,
                start=start,
                page_size=page_size,
            )
            html = fetch_html(url)
            parsed = parse_closedsearch_html(html)
            if not parsed["parse_ok"]:
                raise RuntimeError(f"closedsearch parse failed for {url}")
            if total is None:
                total = parsed["total_results_available"]
            items = list(parsed["items"])
            page_ids = [row["listing_id"] for row in items]
            overlap = seen.intersection(page_ids)
            if overlap:
                raise RuntimeError(
                    "yahoo_auction pagination overlap: "
                    + ", ".join(sorted(overlap)[:5])
                )
            seen.update(page_ids)
            pages_fetched += 1

            page_new = [
                row for row in items if row["listing_id"] not in known_ids
            ]
            page_known = len(items) - len(page_new)
            already_known += page_known
            new_count += len(page_new)
            upserted += upsert_items(engine, items)
            known_ids.update(page_ids)

            if stop_on_novelty and page_known == len(items) and items:
                stopped_reason = "novelty"
                break
            if stop_on_novelty and page_is_all_older_or_equal(items, watermark):
                stopped_reason = "watermark"
                break
            if page_is_at_or_before_lookback(items, lookback_cutoff):
                stopped_reason = "lookback"
                break
            if not items:
                stopped_reason = "empty"
                break
            if page_index + 1 < pages:
                time.sleep(pause_s)
        else:
            stopped_reason = "max_pages"
    except YahooRateLimited as exc:
        rate_limited = True
        stopped_reason = "rate_limited"
        rate_limit_error = str(exc)
        print(
            f"yahoo_auction rate_limited query={query!r} "
            f"pages_fetched={pages_fetched} detail={rate_limit_error}",
            flush=True,
        )

    return {
        "marketplace": "yahoo_auction",
        "query": query,
        "upserted": upserted,
        "unique_ids": len(seen),
        "new_count": new_count,
        "already_known": already_known,
        "discovery_pages": pages_fetched,
        "total_results_available": total,
        "stopped_reason": stopped_reason,
        "rate_limited": rate_limited,
        "rate_limit_error": rate_limit_error,
    }


def ingest_yahoo_fleamarket(
    engine: Engine,
    *,
    query: str,
    pages: int = DEFAULT_MAX_PAGES,
    pause_s: float = DEFAULT_FLEA_PAUSE_S,
    known_ids: set[str] | None = None,
    watermark: datetime | None = None,
    lookback_cutoff: datetime | None = None,
    stop_on_novelty: bool = True,
) -> dict[str, Any]:
    """Paginate フリマ sold search (search-only) and upsert comps."""

    if known_ids is None:
        known_ids, loaded_watermark = load_known_listings(
            engine,
            "yahoo_fleamarket",
        )
        if watermark is None:
            watermark = loaded_watermark
    elif watermark is None:
        _, watermark = load_known_listings(engine, "yahoo_fleamarket")

    seen: set[str] = set()
    upserted = 0
    new_count = 0
    already_known = 0
    pages_fetched = 0
    total: int | None = None
    stopped_reason = "max_pages"
    rate_limited = False
    rate_limit_error: str | None = None
    # Same Yahoo auction id can appear on フリマ search; auction wins.
    auction_ids = load_yahoo_auction_ids(engine)

    try:
        for page in range(1, max(1, pages) + 1):
            url = build_yahoo_fleamarket_search_url(query, page=page)
            html = fetch_html(url)
            parsed = parse_sold_search_html(html)
            if not parsed["parse_ok"]:
                raise RuntimeError(f"flea sold parse failed for {url}")
            if total is None:
                total = parsed["total_results_available"]
            items = [
                row
                for row in list(parsed["items"])
                if row["listing_id"] not in auction_ids
            ]
            page_ids = [row["listing_id"] for row in items]
            overlap = seen.intersection(page_ids)
            if overlap:
                raise RuntimeError(
                    "yahoo_fleamarket pagination overlap: "
                    + ", ".join(sorted(overlap)[:5])
                )
            seen.update(page_ids)
            pages_fetched += 1

            page_new = [
                row for row in items if row["listing_id"] not in known_ids
            ]
            page_known = len(items) - len(page_new)
            already_known += page_known
            new_count += len(page_new)
            upserted += upsert_items(engine, items)
            known_ids.update(page_ids)

            if stop_on_novelty and page_known == len(items) and items:
                stopped_reason = "novelty"
                break
            if stop_on_novelty and page_is_all_older_or_equal(items, watermark):
                stopped_reason = "watermark"
                break
            if page_is_at_or_before_lookback(items, lookback_cutoff):
                stopped_reason = "lookback"
                break
            if not items:
                stopped_reason = "empty"
                break
            if page < pages:
                time.sleep(pause_s)
        else:
            stopped_reason = "max_pages"
    except YahooRateLimited as exc:
        rate_limited = True
        stopped_reason = "rate_limited"
        rate_limit_error = str(exc)
        print(
            f"yahoo_fleamarket rate_limited query={query!r} "
            f"pages_fetched={pages_fetched} detail={rate_limit_error}",
            flush=True,
        )

    return {
        "marketplace": "yahoo_fleamarket",
        "query": query,
        "upserted": upserted,
        "unique_ids": len(seen),
        "new_count": new_count,
        "already_known": already_known,
        "discovery_pages": pages_fetched,
        "total_results_available": total,
        "stopped_reason": stopped_reason,
        "rate_limited": rate_limited,
        "rate_limit_error": rate_limit_error,
    }


def ingest_yahoo_jp_for_queries(
    engine: Engine,
    *,
    queries: list[str],
    auction_pages: int = DEFAULT_MAX_PAGES,
    flea_pages: int = DEFAULT_MAX_PAGES,
    page_size: int = 100,
    auction_pause_s: float = DEFAULT_AUCTION_PAUSE_S,
    flea_pause_s: float = DEFAULT_FLEA_PAUSE_S,
    include_auction: bool = True,
    include_fleamarket: bool = True,
    stop_on_novelty: bool = True,
) -> dict[str, Any]:
    """Run enabled Yahoo JP adapters for each search query."""

    results: list[dict[str, Any]] = []
    for query in queries:
        normalized = " ".join(str(query).split())
        if not normalized:
            continue
        if include_auction:
            results.append(
                ingest_yahoo_auctions(
                    engine,
                    query=normalized,
                    pages=auction_pages,
                    page_size=page_size,
                    pause_s=auction_pause_s,
                    stop_on_novelty=stop_on_novelty,
                )
            )
            if results[-1].get("rate_limited"):
                break
        if include_fleamarket:
            results.append(
                ingest_yahoo_fleamarket(
                    engine,
                    query=normalized,
                    pages=flea_pages,
                    pause_s=flea_pause_s,
                    stop_on_novelty=stop_on_novelty,
                )
            )
            if results[-1].get("rate_limited"):
                break
    cleared_masked = clear_masked_yahoo_sellers(engine)
    seller_backfill = backfill_yahoo_sellers_from_buyee(engine)
    seller_backfill += backfill_buyee_sellers_from_yahoo(engine)
    # Closed-search only stores opaque ids; recover names from detail pages.
    seller_enrich = {
        "yahoo_auction": enrich_opaque_yahoo_sellers(
            engine,
            "yahoo_auction",
            limit=80,
            pause_s=0.2,
        ),
        "yahoo_fleamarket": enrich_opaque_yahoo_sellers(
            engine,
            "yahoo_fleamarket",
            limit=80,
            pause_s=0.2,
        ),
    }
    return {
        "queries": len(queries),
        "steps": results,
        "upserted": sum(int(step.get("upserted") or 0) for step in results),
        "new_count": sum(int(step.get("new_count") or 0) for step in results),
        "rate_limited": any(bool(step.get("rate_limited")) for step in results),
        "seller_names_cleared_masked": cleared_masked,
        "seller_names_backfilled": seller_backfill,
        "seller_names_enriched": seller_enrich,
    }


def refresh_yahoo_marketplace_for_account(
    engine: Engine,
    *,
    marketplace: str,
    pages: int = DEFAULT_MAX_PAGES,
    page_size: int = 100,
    pause_s: float | None = None,
    stop_on_novelty: bool = True,
    lookback_days: int | None = 3,
    fallback_queries: list[str] | None = None,
) -> dict[str, Any]:
    """Refresh one Yahoo marketplace from enabled artist targets."""

    if marketplace not in {"yahoo_auction", "yahoo_fleamarket"}:
        raise ValueError(f"Unsupported Yahoo marketplace: {marketplace}")

    queries = enabled_yahoo_queries(engine, marketplace)
    if not queries and fallback_queries:
        queries = [
            " ".join(str(query).split())
            for query in fallback_queries
            if " ".join(str(query).split())
        ]
    if not queries:
        return {
            "marketplace": marketplace,
            "state": "skipped",
            "stopped_reason": "disabled",
            "queries": 0,
            "steps": [],
            "upserted": 0,
            "new_count": 0,
            "already_known": 0,
            "discovery_pages": 0,
            "rate_limited": False,
        }

    known_ids, watermark = load_known_listings(engine, marketplace)
    lookback_cutoff = None
    if lookback_days is not None:
        lookback_cutoff = auction_ending_cutoff(
            engine,
            marketplace,
            lookback_days=lookback_days,
        )
    steps: list[dict[str, Any]] = []
    rate_limited = False
    for query in queries:
        try:
            if marketplace == "yahoo_auction":
                step = ingest_yahoo_auctions(
                    engine,
                    query=query,
                    pages=pages,
                    page_size=page_size,
                    pause_s=(
                        DEFAULT_AUCTION_PAUSE_S if pause_s is None else pause_s
                    ),
                    known_ids=known_ids,
                    watermark=watermark,
                    lookback_cutoff=lookback_cutoff,
                    stop_on_novelty=stop_on_novelty,
                )
            else:
                step = ingest_yahoo_fleamarket(
                    engine,
                    query=query,
                    pages=pages,
                    pause_s=(
                        DEFAULT_FLEA_PAUSE_S if pause_s is None else pause_s
                    ),
                    known_ids=known_ids,
                    watermark=watermark,
                    lookback_cutoff=lookback_cutoff,
                    stop_on_novelty=stop_on_novelty,
                )
        except YahooFetchError as exc:
            steps.append(
                {
                    "marketplace": marketplace,
                    "query": query,
                    "upserted": 0,
                    "unique_ids": 0,
                    "new_count": 0,
                    "already_known": 0,
                    "discovery_pages": 0,
                    "stopped_reason": "fetch_error",
                    "rate_limited": False,
                    "error": str(exc),
                }
            )
            continue
        steps.append(step)
        if step.get("rate_limited"):
            rate_limited = True
            break

    state = "rate_limited" if rate_limited else "done"
    cleared_masked = clear_masked_yahoo_sellers(engine)
    seller_backfill = backfill_yahoo_sellers_from_buyee(engine)
    seller_backfill += backfill_buyee_sellers_from_yahoo(engine)
    # フリマ item detail is sticky-429 under refresh; keep search-only.
    # Opaque seller names can drain offline via enrich_all_* helpers.
    if marketplace == "yahoo_fleamarket":
        seller_enrich = {
            "skipped": True,
            "seller_enrich_skipped": True,
            "reason": "search_only_no_detail",
            "sampled": 0,
            "fetched": 0,
            "failed": 0,
            "names_applied": 0,
            "stopped_early": False,
        }
    else:
        seller_enrich = enrich_opaque_yahoo_sellers(
            engine,
            marketplace,
            limit=120,
            pause_s=0.25,
        )
        if seller_enrich.get("stopped_early"):
            rate_limited = True
            state = "rate_limited"
    rate_limit_error = next(
        (
            str(step.get("rate_limit_error") or "").strip()
            for step in steps
            if str(step.get("rate_limit_error") or "").strip()
        ),
        None,
    )
    if (
        rate_limit_error is None
        and marketplace != "yahoo_fleamarket"
        and seller_enrich.get("stopped_early")
    ):
        rate_limit_error = (
            "Seller-detail enrich stopped early after repeated "
            "HTTP 429/503 responses."
        )
    return {
        "marketplace": marketplace,
        "state": state,
        "stopped_reason": (
            "rate_limited"
            if rate_limited
            else (
                steps[-1].get("stopped_reason")
                if steps
                else "empty"
            )
        ),
        "queries": len(queries),
        "steps": steps,
        "upserted": sum(int(step.get("upserted") or 0) for step in steps),
        "new_count": sum(int(step.get("new_count") or 0) for step in steps),
        "already_known": sum(
            int(step.get("already_known") or 0) for step in steps
        ),
        "discovery_pages": sum(
            int(step.get("discovery_pages") or 0) for step in steps
        ),
        "rate_limited": rate_limited,
        "rate_limit_error": rate_limit_error,
        "seller_names_cleared_masked": cleared_masked,
        "seller_names_backfilled": seller_backfill,
        "seller_names_enriched": seller_enrich,
    }
