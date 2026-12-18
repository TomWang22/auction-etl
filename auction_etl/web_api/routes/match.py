"""Match-new-listings queue + assignment (Streamlit auction_intake parity)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from auction_etl.auth.context import AccountContext
from auction_etl.services.auction_intake import (
    apply_assignment,
    list_alert_history,
    list_assignment_audit,
    list_cohort_summary,
    list_current_alerts,
    list_exact_pressings,
    list_match_basis_options,
    list_queue_marketplaces,
    list_unassigned_auctions,
    preview_assignment,
    queue_count,
)
from auction_etl.services.discogs_client import DiscogsClient, DiscogsRateLimitError
from auction_etl.services.discogs_identity import search_user_catalog
from auction_etl.web_api.auth_oidc import require_account
from auction_etl.web_api.db import get_engine
from auction_etl.web_api.serialize import jsonable

router = APIRouter(prefix="/api/match", tags=["match"])


class AssignmentBody(BaseModel):
    marketplace: str = Field(min_length=1, max_length=64)
    listing_id: str = Field(min_length=1, max_length=128)
    pressing_id: int = Field(ge=1)
    match_basis: str = Field(min_length=1, max_length=128)
    match_confidence: float = Field(ge=0.0, le=1.0)
    reviewer: str = Field(min_length=1, max_length=200)
    reason: str = Field(min_length=12, max_length=4000)
    scope_confirmed: bool = False


class ApplyBody(AssignmentBody):
    confirmation_token: str = Field(min_length=8, max_length=512)


class DiscogsSearchBody(BaseModel):
    query: str = Field(min_length=2, max_length=200)
    artist: str | None = None
    title: str | None = None
    media_type: str | None = None
    disc_count: int | None = Field(default=None, ge=0, le=200)


def _find_queue_row(
    *,
    account_id: object,
    marketplace: str,
    listing_id: str,
) -> dict[str, Any] | None:
    rows = list_unassigned_auctions(
        get_engine(),
        account_id=account_id,
        limit=50,
        marketplace=marketplace,
        search=listing_id,
    )
    market = marketplace.casefold().strip()
    listing = listing_id.strip()
    for row in rows:
        if (
            str(row.get("marketplace") or "").casefold().strip() == market
            and str(row.get("listing_id") or "").strip() == listing
        ):
            return row
    return None


@router.get("/queue")
def match_queue(
    q: str = Query(default=""),
    marketplace: str = Query(default=""),
    limit: int = Query(default=200, ge=1, le=2000),
    account: AccountContext = Depends(require_account),
) -> dict[str, object]:
    engine = get_engine()
    rows = list_unassigned_auctions(
        engine,
        account_id=account.account_id,
        limit=limit,
        marketplace=marketplace or None,
        search=q or None,
    )
    slim = []
    for row in rows:
        item = {key: value for key, value in row.items() if key != "auction_payload"}
        slim.append(jsonable(item))
    return {
        "rows": slim,
        "total": queue_count(engine, account_id=account.account_id),
        "marketplaces": list_queue_marketplaces(
            engine,
            account_id=account.account_id,
        ),
        "limit": limit,
    }


@router.get("/queue/{marketplace}/{listing_id}")
def match_queue_detail(
    marketplace: str,
    listing_id: str,
    account: AccountContext = Depends(require_account),
) -> dict[str, object]:
    row = _find_queue_row(
        account_id=account.account_id,
        marketplace=marketplace,
        listing_id=listing_id,
    )
    if row is None:
        raise HTTPException(status_code=404, detail="Queue listing not found.")
    return jsonable(row)


@router.get("/alerts")
def match_alerts(
    limit: int = Query(default=500, ge=1, le=5000),
    account: AccountContext = Depends(require_account),
) -> dict[str, object]:
    """Completeness alerts tab (Streamlit Match parity)."""
    engine = get_engine()
    try:
        current = list_current_alerts(
            engine, account_id=account.account_id, limit=limit
        )
        history = list_alert_history(
            engine, account_id=account.account_id, limit=min(limit * 2, 2000)
        )
    except Exception as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    critical = sum(1 for row in current if str(row.get("severity") or "") == "CRITICAL")
    warning = sum(1 for row in current if str(row.get("severity") or "") == "WARNING")
    return {
        "rows": [jsonable(row) for row in current],
        "history": [jsonable(row) for row in history],
        "total": len(current),
        "stats": {
            "current": len(current),
            "critical": critical,
            "warning": warning,
            "history": len(history),
        },
    }


@router.get("/cohorts")
def match_cohorts(
    account: AccountContext = Depends(require_account),
) -> dict[str, object]:
    """Cohort reporting tab (Streamlit Match parity)."""
    try:
        rows = list_cohort_summary(get_engine(), account_id=account.account_id)
    except Exception as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"rows": [jsonable(row) for row in rows], "total": len(rows)}


@router.get("/audit")
def match_audit(
    limit: int = Query(default=200, ge=1, le=5000),
    account: AccountContext = Depends(require_account),
) -> dict[str, object]:
    """Assignment audit tab (Streamlit Match parity)."""
    try:
        rows = list_assignment_audit(
            get_engine(), account_id=account.account_id, limit=limit
        )
    except Exception as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"rows": [jsonable(row) for row in rows], "total": len(rows)}


@router.get("/pressings")
def match_pressings(
    q: str = Query(default=""),
    limit: int = Query(default=200, ge=1, le=2000),
    account: AccountContext = Depends(require_account),
) -> dict[str, object]:
    _ = account
    rows = list_exact_pressings(get_engine())
    needle = q.strip().casefold()
    if needle:
        filtered: list[dict[str, Any]] = []
        for row in rows:
            hay = " ".join(
                str(row.get(key) or "")
                for key in (
                    "pressing_id",
                    "display_artist",
                    "display_title",
                    "catalog_number",
                    "media_type",
                )
            ).casefold()
            if needle in hay:
                filtered.append(row)
        rows = filtered
    return {
        "rows": [jsonable(row) for row in rows[:limit]],
        "total": len(rows),
        "limit": limit,
    }


@router.get("/basis-options")
def match_basis_options(
    account: AccountContext = Depends(require_account),
) -> dict[str, object]:
    _ = account
    try:
        options = list_match_basis_options(get_engine())
    except Exception as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"options": options}


@router.post("/discogs/search")
def match_discogs_search(
    body: DiscogsSearchBody,
    account: AccountContext = Depends(require_account),
) -> dict[str, object]:
    """Discogs lookup to seed pressing search (same helper as Review)."""
    _ = account
    try:
        hits = search_user_catalog(
            DiscogsClient(timeout=10.0),
            artist=body.artist,
            title=body.title,
            query=body.query.strip(),
            listing_media=body.media_type,
            listing_disc_count=body.disc_count,
        )
    except DiscogsRateLimitError as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Discogs search failed: {exc}",
        ) from exc
    rows = [jsonable(hit) for hit in (hits or [])[:40] if isinstance(hit, dict)]
    return {"rows": rows, "total": len(rows), "query": body.query.strip()}


@router.post("/preview")
def match_preview(
    body: AssignmentBody,
    account: AccountContext = Depends(require_account),
) -> dict[str, object]:
    if not body.scope_confirmed:
        raise HTTPException(
            status_code=400,
            detail="Confirm that this assignment identifies the exact pressing only.",
        )
    try:
        preview = preview_assignment(
            get_engine(),
            account_id=account.account_id,
            marketplace=body.marketplace,
            listing_id=body.listing_id,
            pressing_id=body.pressing_id,
            match_basis=body.match_basis,
            match_confidence=body.match_confidence,
            reviewer=body.reviewer,
            reason=body.reason,
            scope_confirmed=body.scope_confirmed,
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return jsonable(preview)


@router.post("/apply")
def match_apply(
    body: ApplyBody,
    account: AccountContext = Depends(require_account),
) -> dict[str, object]:
    if not body.scope_confirmed:
        raise HTTPException(
            status_code=400,
            detail="Confirm that this assignment identifies the exact pressing only.",
        )
    try:
        result = apply_assignment(
            get_engine(),
            account_id=account.account_id,
            user_id=account.user_id,
            marketplace=body.marketplace,
            listing_id=body.listing_id,
            pressing_id=body.pressing_id,
            match_basis=body.match_basis,
            match_confidence=body.match_confidence,
            reviewer=body.reviewer,
            reason=body.reason,
            scope_confirmed=True,
            confirmation_token=body.confirmation_token,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return jsonable(result)
