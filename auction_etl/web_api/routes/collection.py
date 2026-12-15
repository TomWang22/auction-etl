"""My collection JSON API."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from auction_etl.auth.context import AccountContext
from auction_etl.services.collection_api import (
    classify_pending_queue,
    clear_pending_queue,
    dismiss_pending_purchase,
    import_purchase_text,
    land_ready_pending,
    load_acquisition_rows,
    load_shelf_rows,
    load_shelf_stats,
    load_spend_rows,
)
from auction_etl.web_api.auth_oidc import require_account
from auction_etl.web_api.db import get_engine

router = APIRouter(prefix="/api/collection", tags=["collection"])


class ImportPasteBody(BaseModel):
    text: str = Field(min_length=1, max_length=2_000_000)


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


@router.get("/spend")
def spend(account: AccountContext = Depends(require_account)) -> dict[str, Any]:
    return load_spend_rows(get_engine(), str(account.account_id))
