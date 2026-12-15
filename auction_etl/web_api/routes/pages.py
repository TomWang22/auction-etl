"""Generic migrated page summaries."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from auction_etl.auth.context import AccountContext
from auction_etl.services.page_summaries import page_summary
from auction_etl.web_api.auth_oidc import require_account
from auction_etl.web_api.db import get_engine

router = APIRouter(prefix="/api/pages", tags=["pages"])


@router.get("/{slug}")
def get_page(
    slug: str,
    account: AccountContext = Depends(require_account),
) -> dict[str, Any]:
    payload = page_summary(
        get_engine(),
        account_id=str(account.account_id),
        slug=slug,
    )
    if payload is None:
        raise HTTPException(status_code=404, detail="Unknown page.")
    return payload
