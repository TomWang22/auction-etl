"""Tracked artists API for the React Artists page."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from auction_etl.auth.context import AccountContext
from auction_etl.services.artist_tracking import (
    MARKETPLACE_LABELS,
    SUPPORTED_MARKETPLACES,
    build_ebay_search_url,
    build_gripsweat_search_url,
    build_yahoo_auction_search_url,
    build_yahoo_fleamarket_search_url,
    list_account_tracked_artists,
    remove_account_artist,
    set_account_artist_enabled,
    upsert_account_artist,
)
from auction_etl.web_api.auth_oidc import require_account
from auction_etl.web_api.db import get_engine
from auction_etl.web_api.serialize import jsonable

router = APIRouter(prefix="/api/artists", tags=["artists"])


class ArtistUpsertBody(BaseModel):
    name: str = Field(min_length=1)
    marketplaces: list[str] = Field(default_factory=lambda: list(SUPPORTED_MARKETPLACES))


class ArtistEnabledBody(BaseModel):
    enabled: bool


def _search_links(name: str, query: str) -> dict[str, str]:
    q = (query or name).strip() or name
    return {
        "ebay": build_ebay_search_url(q),
        "gripsweat": build_gripsweat_search_url(q),
        "yahoo_auction": build_yahoo_auction_search_url(q),
        "yahoo_fleamarket": build_yahoo_fleamarket_search_url(q),
    }


def _artist_payload(artist: dict) -> dict:
    name = str(artist.get("name") or "")
    query = str(artist.get("query") or name)
    targets = artist.get("targets") if isinstance(artist.get("targets"), dict) else {}
    enabled_markets = [
        key
        for key in SUPPORTED_MARKETPLACES
        if isinstance(targets.get(key), dict) and bool(targets[key].get("enabled"))
    ]
    return jsonable(
        {
            "id": artist.get("id"),
            "name": name,
            "query": query,
            "enabled": bool(artist.get("enabled")),
            "marketplaces": enabled_markets,
            "marketplace_labels": [MARKETPLACE_LABELS[k] for k in enabled_markets],
            "search_links": _search_links(name, query),
            "targets": targets,
        }
    )


@router.get("")
def list_artists(
    account: AccountContext = Depends(require_account),
) -> dict[str, object]:
    rows = list_account_tracked_artists(
        get_engine(),
        account_id=account.account_id,
    )
    artists = [_artist_payload(row) for row in rows]
    return {
        "rows": artists,
        "total": len(artists),
        "marketplace_labels": dict(MARKETPLACE_LABELS),
        "supported_marketplaces": list(SUPPORTED_MARKETPLACES),
    }


@router.post("")
def upsert_artist(
    body: ArtistUpsertBody,
    account: AccountContext = Depends(require_account),
) -> dict[str, object]:
    markets = [m.strip().casefold() for m in body.marketplaces if m.strip()]
    if not markets:
        markets = list(SUPPORTED_MARKETPLACES)
    try:
        artist = upsert_account_artist(
            get_engine(),
            account_id=account.account_id,
            user_id=account.user_id,
            name=body.name,
            marketplaces=markets,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return _artist_payload(artist)


@router.patch("/{artist_id}/enabled")
def set_enabled(
    artist_id: str,
    body: ArtistEnabledBody,
    account: AccountContext = Depends(require_account),
) -> dict[str, str]:
    try:
        set_account_artist_enabled(
            get_engine(),
            account_id=account.account_id,
            user_id=account.user_id,
            artist_id=artist_id,
            enabled=body.enabled,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"status": "ok"}


@router.delete("/{artist_id}")
def delete_artist(
    artist_id: str,
    account: AccountContext = Depends(require_account),
) -> dict[str, str]:
    try:
        remove_account_artist(
            get_engine(),
            account_id=account.account_id,
            user_id=account.user_id,
            artist_id=artist_id,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"status": "ok"}
