"""My collection JSON API."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query

from auction_etl.auth.context import AccountContext
from auction_etl.services.collection_api import (
    load_acquisition_rows,
    load_shelf_rows,
    load_shelf_stats,
    load_spend_rows,
)
from auction_etl.web_api.auth_oidc import require_account
from auction_etl.web_api.db import get_engine

router = APIRouter(prefix="/api/collection", tags=["collection"])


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


@router.get("/spend")
def spend(account: AccountContext = Depends(require_account)) -> dict[str, Any]:
    return load_spend_rows(get_engine(), str(account.account_id))
