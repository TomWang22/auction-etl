"""My collection JSON API."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from auction_etl.auth.context import AccountContext
from auction_etl.services.collection_api import (
    apply_shelf_discogs,
    classify_pending_queue,
    clear_pending_queue,
    dismiss_pending_purchase,
    import_headed_buyee,
    import_headed_ebay,
    import_manual_copy,
    import_purchase_text,
    land_pick_pending,
    land_ready_pending,
    load_acquisition_rows,
    load_shelf_rows,
    load_shelf_stats,
    match_shelf_discogs,
    load_spend_rows,
    patch_shelf_anatomy,
)
from auction_etl.web_api.auth_oidc import require_account
from auction_etl.web_api.db import get_engine

router = APIRouter(prefix="/api/collection", tags=["collection"])


class ImportPasteBody(BaseModel):
    text: str = Field(min_length=1, max_length=2_000_000)


class ImportManualBody(BaseModel):
    where: str = Field(min_length=1, max_length=256)
    catalog: str = Field(default="", max_length=128)
    title: str = Field(default="", max_length=512)
    paid: float | None = None
    currency: str = Field(default="USD", max_length=8)
    paid_on: str | None = Field(default=None, max_length=32)


class LandPickBody(BaseModel):
    external_id: str = Field(min_length=1, max_length=256)
    pressing_id: int = Field(ge=1)


class HeadedBuyeeBody(BaseModel):
    force: bool = False


class ShelfAnatomyBody(BaseModel):
    marketplace: str = Field(min_length=1, max_length=64)
    listing_id: str = Field(min_length=1, max_length=256)
    manual_condition_media: str | None = None
    manual_condition_cover: str | None = None
    manual_obi: bool | None = None
    manual_insert_present: bool | None = None
    manual_poster_present: bool | None = None
    manual_sealed: bool | None = None
    manual_rental: bool | None = None
    manual_sticker: bool | None = None
    manual_completeness_notes: str | None = Field(default=None, max_length=4000)
    manual_collector_notes: str | None = Field(default=None, max_length=4000)
    manual_catalog_number: str | None = Field(default=None, max_length=128)
    manual_media_type: str | None = Field(default=None, max_length=64)
    manual_region: str | None = Field(default=None, max_length=64)
    manual_disc_count: int | None = Field(default=None, ge=0, le=20000)
    manual_pressing_type: str | None = Field(default=None, max_length=64)
    manual_verdict: str | None = Field(default=None, max_length=64)
    manual_purchase_price: float | None = None
    manual_purchase_currency: str | None = Field(default=None, max_length=8)
    manual_purchase_date: str | None = Field(default=None, max_length=32)
    manual_delivered_on: str | None = Field(default=None, max_length=32)
    manual_purchase_notes: str | None = Field(default=None, max_length=8000)


class ShelfDiscogsApplyBody(BaseModel):
    marketplace: str = Field(min_length=1, max_length=64)
    listing_id: str = Field(min_length=1, max_length=256)
    release_id: int = Field(ge=1)


@router.patch("/shelf/anatomy")
def shelf_anatomy_patch(
    body: ShelfAnatomyBody,
    account: AccountContext = Depends(require_account),
) -> dict[str, Any]:
    """Save Review-style conditions / completeness for one owned copy."""
    payload = body.model_dump(exclude_none=True)
    marketplace = str(payload.pop("marketplace", "") or "")
    listing_id = str(payload.pop("listing_id", "") or "")
    return patch_shelf_anatomy(
        get_engine(),
        account_id=str(account.account_id),
        user_id=str(account.user_id),
        marketplace=marketplace,
        listing_id=listing_id,
        values=payload,
    )


@router.post("/shelf/discogs/apply")
def shelf_discogs_apply(
    body: ShelfDiscogsApplyBody,
    account: AccountContext = Depends(require_account),
) -> dict[str, Any]:
    """Use this Discogs release on a My collection copy."""
    return apply_shelf_discogs(
        get_engine(),
        account_id=str(account.account_id),
        user_id=str(account.user_id),
        marketplace=body.marketplace,
        listing_id=body.listing_id,
        release_id=body.release_id,
    )


@router.post("/shelf/discogs-match")
def shelf_discogs_match(
    account: AccountContext = Depends(require_account),
) -> dict[str, Any]:
    """Match owned copies to Discogs pressings by catalog (API when needed)."""
    return match_shelf_discogs(
        get_engine(),
        account_id=str(account.account_id),
        user_id=str(account.user_id),
    )


@router.get("/shelf")
def shelf(account: AccountContext = Depends(require_account)) -> dict[str, Any]:
    return load_shelf_rows(get_engine(), str(account.account_id))


@router.get("/stats")
def stats(
    grain: str = Query(default="year"),
    account: AccountContext = Depends(require_account),
) -> dict[str, Any]:
    cleaned = grain.strip().lower()
    if cleaned not in {"week", "month", "year"}:
        cleaned = "year"
    return load_shelf_stats(
        get_engine(),
        str(account.account_id),
        grain=cleaned,
    )


@router.get("/acquisition")
def acquisition(account: AccountContext = Depends(require_account)) -> dict[str, Any]:
    return load_acquisition_rows(get_engine(), str(account.account_id))


@router.post("/import/paste")
def import_paste(
    body: ImportPasteBody,
    account: AccountContext = Depends(require_account),
) -> dict[str, Any]:
    """Parse a pasted Buyee / eBay / Record City page into the pending queue."""
    return import_purchase_text(str(account.account_id), body.text)


@router.post("/import/manual")
def import_manual(
    body: ImportManualBody,
    account: AccountContext = Depends(require_account),
) -> dict[str, Any]:
    """Queue one hand-typed copy (Facebook Marketplace, private sale, shop)."""
    return import_manual_copy(
        str(account.account_id),
        where=body.where,
        catalog=body.catalog,
        title=body.title,
        paid=body.paid,
        currency=body.currency,
        paid_on=body.paid_on,
    )


@router.delete("/import/pending/{external_id}")
def import_dismiss(
    external_id: str,
    account: AccountContext = Depends(require_account),
) -> dict[str, Any]:
    result = dismiss_pending_purchase(str(account.account_id), external_id)
    if not result.get("ok"):
        raise HTTPException(status_code=400, detail=str(result.get("note") or "Dismiss failed."))
    return result


@router.delete("/import/pending")
def import_clear(account: AccountContext = Depends(require_account)) -> dict[str, Any]:
    return clear_pending_queue(str(account.account_id))


@router.get("/import/classify")
def import_classify(account: AccountContext = Depends(require_account)) -> dict[str, Any]:
    """Classify pending purchases against warehouse listings."""
    return classify_pending_queue(get_engine(), str(account.account_id))


@router.post("/import/land-ready")
def import_land_ready(account: AccountContext = Depends(require_account)) -> dict[str, Any]:
    """Land ready pending purchases onto the shelf; clear already-owned rows."""
    try:
        return land_ready_pending(
            get_engine(),
            account_id=str(account.account_id),
            user_id=str(account.user_id),
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.post("/import/land-pick")
def import_land_pick(
    body: LandPickBody,
    account: AccountContext = Depends(require_account),
) -> dict[str, Any]:
    """Land one multi-pressing pick with the chosen warehouse pressing."""
    result = land_pick_pending(
        get_engine(),
        account_id=str(account.account_id),
        external_id=body.external_id,
        pressing_id=body.pressing_id,
        user_id=str(account.user_id),
    )
    if not result.get("ok"):
        raise HTTPException(status_code=400, detail=str(result.get("note") or "Land pick failed."))
    return result


@router.post("/import/headed/ebay")
def import_headed_ebay_route(
    account: AccountContext = Depends(require_account),
) -> dict[str, Any]:
    """Open headed eBay purchase history, queue purchases, fill empty shelf facts."""
    try:
        return import_headed_ebay(
            get_engine(),
            str(account.account_id),
            user_id=str(account.user_id),
        )
    except Exception as exc:
        raise HTTPException(
            status_code=503,
            detail=f"eBay headed sync failed: {exc}",
        ) from exc


@router.post("/import/headed/buyee")
def import_headed_buyee_route(
    body: HeadedBuyeeBody | None = None,
    account: AccountContext = Depends(require_account),
) -> dict[str, Any]:
    """Open headed Buyee packages, queue purchases, fill empty shelf facts."""
    force = bool(body.force) if body is not None else False
    try:
        return import_headed_buyee(
            get_engine(),
            str(account.account_id),
            user_id=str(account.user_id),
            force=force,
        )
    except Exception as exc:
        raise HTTPException(
            status_code=503,
            detail=f"Buyee headed sync failed: {exc}",
        ) from exc


@router.get("/spend")
def spend(
    grain: str = Query("month"),
    account: AccountContext = Depends(require_account),
) -> dict[str, Any]:
    return load_spend_rows(
        get_engine(),
        str(account.account_id),
        grain=grain,
    )
