"""Sales-by-pressing analytics endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from auction_etl.auth.context import AccountContext
from auction_etl.services.discogs_identity import (
    canonical_artist_display,
    canonical_artist_key,
)
from auction_etl.services.pressing_analytics import (
    load_catalog_options,
    load_sales_for_catalog,
)
from auction_etl.services.tracked_listing_scope import (
    enabled_tracked_artist_names,
    listing_belongs_to_tracked_artists,
)
from auction_etl.web_api.auth_oidc import require_account
from auction_etl.web_api.db import get_engine


def _collapse_artist_names(*groups: list[str] | tuple[str, ...]) -> list[str]:
    """One option per artist family (EN / kana / Hanzi aliases → one label)."""
    preferred: dict[str, str] = {}
    for group in groups:
        for raw in group:
            text = str(raw or "").strip()
            if not text:
                continue
            display = canonical_artist_display(text) or text
            # Key off the resolved display so slash/paren credits collapse too.
            key = canonical_artist_key(display) or display.casefold()
            preferred.setdefault(key, display)
    return sorted(preferred.values(), key=lambda value: value.casefold())

router = APIRouter(prefix="/api/analytics", tags=["analytics"])


@router.get("/pressings")
def catalog_options(
    q: str = Query(default=""),
    artist: str = Query(default=""),
    limit: int = Query(default=200, ge=1, le=1000),
    tracked_only: bool = Query(default=True),
    account: AccountContext = Depends(require_account),
) -> dict[str, object]:
    # Fetch a wider pool, then keep tracked artists so noise (e.g. Ricky) drops out.
    fetch_limit = min(1000, max(limit * 5, limit))
    rows = load_catalog_options(get_engine(), search=q, limit=fetch_limit)
    tracked = enabled_tracked_artist_names(
        get_engine(),
        account_id=account.account_id,
    )
    if tracked_only and tracked:
        rows = [
            row
            for row in rows
            if listing_belongs_to_tracked_artists(
                title=row.get("album_title") or row.get("catalog_number"),
                artist=row.get("artist_name"),
                tracked_names=tracked,
            )
        ]

    artist_names = [
        str(row.get("artist_name") or "").strip()
        for row in rows
        if str(row.get("artist_name") or "").strip()
    ]
    # Artist-first: collapse EN/JP aliases so the picker is not a duplicate soup.
    artist_choices = _collapse_artist_names(list(tracked or ()), artist_names)
    tracked_labels = _collapse_artist_names(list(tracked or ()))

    artist_filter = artist.strip()
    if not artist_filter:
        return {
            "rows": [],
            "total": 0,
            "artists": artist_choices,
            "tracked_artists": tracked_labels,
            "tracked_only": bool(tracked_only and tracked),
            "artist": None,
            "requires_artist": True,
        }

    filter_key = canonical_artist_key(artist_filter) or artist_filter.casefold()
    rows = [
        row
        for row in rows
        if listing_belongs_to_tracked_artists(
            title=row.get("album_title") or row.get("catalog_number"),
            artist=row.get("artist_name"),
            tracked_names=(artist_filter,),
        )
        or (canonical_artist_key(str(row.get("artist_name") or "")) == filter_key)
        or artist_filter.casefold() == str(row.get("artist_name") or "").casefold()
    ]

    rows = rows[:limit]
    return {
        "rows": rows,
        "total": len(rows),
        "artists": artist_choices,
        "tracked_artists": tracked_labels,
        "tracked_only": bool(tracked_only and tracked),
        "artist": artist_filter,
        "requires_artist": False,
    }


@router.get("/pressings/sales")
def pressing_sales(
    catalog_number: str = Query(..., min_length=1),
    media_type: str = Query(default=""),
    limit: int = Query(default=500, ge=1, le=2000),
    account: AccountContext = Depends(require_account),
) -> dict[str, object]:
    rows = load_sales_for_catalog(
        get_engine(),
        catalog_number=catalog_number,
        media_type=media_type or None,
        account_id=str(account.account_id),
        limit=limit,
    )
    prices = [
        float(r["gross_price_usd"])
        for r in rows
        if isinstance(r.get("gross_price_usd"), (int, float))
    ]
    bought = sum(1 for r in rows if str(r.get("ownership") or "") == "Bought")
    stats: dict[str, object] = {"sales": len(rows), "bought": bought}
    if prices:
        stats["min_usd"] = round(min(prices), 2)
        stats["max_usd"] = round(max(prices), 2)
        stats["avg_usd"] = round(sum(prices) / len(prices), 2)
    return {
        "catalog_number": catalog_number,
        "media_type": media_type or None,
        "stats": stats,
        "rows": rows,
    }
