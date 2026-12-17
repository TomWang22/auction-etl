"""Review marketplace sales JSON API."""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field

from auction_etl.auth.context import AccountContext
from auction_etl.services.collector_curation import (
    list_condition_grades,
    load_analysis_input,
    load_assignment,
    load_behavior,
    load_condition,
    load_score_snapshot,
    save_analysis_input,
    save_behavior,
    save_condition,
)
from auction_etl.services.discogs_client import DiscogsClient, DiscogsRateLimitError
from auction_etl.services.discogs_fill import apply_release_choice
from auction_etl.services.discogs_identity import search_user_catalog
from auction_etl.services.review_listings import (
    export_review_listings_csv,
    load_review_facets,
    load_review_listing,
    load_review_listings,
    mark_listing_matched,
    save_collector_overrides,
)
from auction_etl.web_api.auth_oidc import require_account
from auction_etl.web_api.db import get_engine
from auction_etl.web_api.serialize import jsonable

router = APIRouter(prefix="/api/review", tags=["review"])


class DiscogsSearchBody(BaseModel):
    query: str = Field(min_length=2, max_length=200)
    artist: str | None = None
    title: str | None = None
    media_type: str | None = None


class DiscogsApplyBody(BaseModel):
    release_id: int = Field(ge=1)


class ConditionSaveBody(BaseModel):
    media_grade_code: str | None = None
    cover_grade_code: str | None = None
    source_media_condition: str | None = None
    source_cover_condition: str | None = None
    condition_factor_override: float | str | None = None
    confidence: float | str | None = None
    notes: str | None = None


class BehaviorSaveBody(BaseModel):
    distinct_bidder_state: str | None = None
    distinct_bidder_count: int | None = None
    distinct_bidder_source: str | None = None
    closing_window_minutes: int | None = None
    closing_window_start_price: float | str | None = None
    notes: str | None = None


class AnalysisSaveBody(BaseModel):
    price_basis: str | None = None
    completeness_market_factor: float | str | None = None
    condition_factor_override: float | str | None = None
    title_strength_score: float | str | None = None
    market_context_score: float | str | None = None
    notes: str | None = None



@router.get("/listings")
def list_listings(
    account: AccountContext = Depends(require_account),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    tab: str = Query("recent"),
    q: str = Query(""),
    marketplace: str = Query(""),
    identity_pile: str = Query("all"),
    seller: str = Query(""),
    media_type: str = Query(""),
    media_group: str = Query(""),
    lot_format: str = Query(""),
    lot_progress: str = Query(""),
    sale_type: str = Query(""),
    verdict: str = Query(""),
    purchase: str = Query(""),
    recent_only: bool = Query(False),
    activity_from: str = Query(""),
    activity_through: str = Query(""),
    enable_price: bool = Query(False),
    price_basis: str = Query("USD normalized total"),
    min_price: float | None = Query(None),
    max_price: float | None = Query(None),
) -> dict[str, Any]:
    return load_review_listings(
        get_engine(),
        account_id=str(account.account_id),
        limit=limit,
        offset=offset,
        tab=tab,
        q=q,
        marketplace=marketplace,
        identity_pile=identity_pile,
        seller=seller,
        media_type=media_type,
        media_group=media_group,
        lot_format=lot_format,
        lot_progress=lot_progress,
        sale_type=sale_type,
        verdict=verdict,
        purchase=purchase,
        recent_only=recent_only,
        activity_from=activity_from,
        activity_through=activity_through,
        enable_price=enable_price,
        price_basis=price_basis,
        min_price=min_price,
        max_price=max_price,
    )


@router.get("/export.csv")
def export_listings_csv(
    account: AccountContext = Depends(require_account),
    tab: str = Query("recent"),
    q: str = Query(""),
    marketplace: str = Query(""),
    identity_pile: str = Query("all"),
    seller: str = Query(""),
    media_type: str = Query(""),
    media_group: str = Query(""),
    lot_format: str = Query(""),
    lot_progress: str = Query(""),
    sale_type: str = Query(""),
    verdict: str = Query(""),
    purchase: str = Query(""),
    recent_only: bool = Query(False),
    activity_from: str = Query(""),
    activity_through: str = Query(""),
    enable_price: bool = Query(False),
    price_basis: str = Query("USD normalized total"),
    min_price: float | None = Query(None),
    max_price: float | None = Query(None),
) -> Response:
    """Download the current Review filter as CSV (up to 5,000 rows)."""
    csv_text, exported, total = export_review_listings_csv(
        get_engine(),
        account_id=str(account.account_id),
        tab=tab,
        q=q,
        marketplace=marketplace,
        identity_pile=identity_pile,
        seller=seller,
        media_type=media_type,
        media_group=media_group,
        lot_format=lot_format,
        lot_progress=lot_progress,
        sale_type=sale_type,
        verdict=verdict,
        purchase=purchase,
        recent_only=recent_only,
        activity_from=activity_from,
        activity_through=activity_through,
        enable_price=enable_price,
        price_basis=price_basis,
        min_price=min_price,
        max_price=max_price,
    )
    filename = "review-listings.csv"
    headers = {
        "Content-Disposition": f'attachment; filename="{filename}"',
        "X-Export-Rows": str(exported),
        "X-Export-Total": str(total),
    }
    return Response(content=csv_text, media_type="text/csv; charset=utf-8", headers=headers)


@router.get("/facets")
def listing_facets(
    account: AccountContext = Depends(require_account),
    tab: str = Query("recent"),
    q: str = Query(""),
    marketplace: str = Query(""),
    seller: str = Query(""),
    media_group: str = Query("Everything"),
    sale_type: str = Query(""),
    verdict: str = Query(""),
    purchase: str = Query(""),
    recent_only: bool = Query(False),
    activity_from: str = Query(""),
    activity_through: str = Query(""),
) -> dict[str, Any]:
    """Media-group + identity-pile counts for the Review breakdown cards."""
    return load_review_facets(
        get_engine(),
        account_id=str(account.account_id),
        tab=tab,
        q=q,
        marketplace=marketplace,
        seller=seller,
        media_group=media_group,
        sale_type=sale_type,
        verdict=verdict,
        purchase=purchase,
        recent_only=recent_only,
        activity_from=activity_from,
        activity_through=activity_through,
    )


@router.get("/listings/{marketplace}/{listing_id}")
def get_listing(
    marketplace: str,
    listing_id: str,
    account: AccountContext = Depends(require_account),
) -> dict[str, Any]:
    row = load_review_listing(
        get_engine(),
        account_id=str(account.account_id),
        marketplace=marketplace,
        listing_id=listing_id,
    )
    if row is None:
        raise HTTPException(status_code=404, detail="Listing not found.")
    return row


@router.patch("/listings/{marketplace}/{listing_id}")
async def patch_listing(
    marketplace: str,
    listing_id: str,
    request: Request,
    account: AccountContext = Depends(require_account),
) -> dict[str, Any]:
    body = await request.json()
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="JSON object required.")
    try:
        return save_collector_overrides(
            get_engine(),
            account_id=str(account.account_id),
            user_id=str(account.user_id),
            marketplace=marketplace,
            listing_id=listing_id,
            values=body,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.post("/listings/{marketplace}/{listing_id}/mark-matched")
async def mark_matched(
    marketplace: str,
    listing_id: str,
    request: Request,
    account: AccountContext = Depends(require_account),
) -> dict[str, Any]:
    """Save collector fields and mark Matched without a Discogs release."""
    values: dict[str, Any] = {}
    raw = await request.body()
    if raw.strip():
        try:
            parsed = json.loads(raw)
        except Exception as exc:
            raise HTTPException(status_code=400, detail="JSON object required.") from exc
        if not isinstance(parsed, dict):
            raise HTTPException(status_code=400, detail="JSON object required.")
        values = parsed
    try:
        if values:
            save_collector_overrides(
                get_engine(),
                account_id=str(account.account_id),
                user_id=str(account.user_id),
                marketplace=marketplace,
                listing_id=listing_id,
                values=values,
            )
        marked = mark_listing_matched(
            get_engine(),
            account_id=str(account.account_id),
            user_id=str(account.user_id),
            marketplace=marketplace,
            listing_id=listing_id,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc

    detail = load_review_listing(
        get_engine(),
        account_id=str(account.account_id),
        marketplace=marketplace,
        listing_id=listing_id,
    )
    if marked != 1:
        raise HTTPException(
            status_code=409,
            detail="The form was saved. This sale was not moved to Matched.",
        )
    return detail or {
        "marketplace": marketplace,
        "listing_id": listing_id,
        "identity_status": "filled_manual",
        "marked": marked,
    }


@router.post("/listings/{marketplace}/{listing_id}/discogs/search")
def discogs_search(
    marketplace: str,
    listing_id: str,
    body: DiscogsSearchBody,
    account: AccountContext = Depends(require_account),
) -> dict[str, Any]:
    """Typed Discogs lookup — year, album, or catalog (Streamlit pressing search)."""
    row = load_review_listing(
        get_engine(),
        account_id=str(account.account_id),
        marketplace=marketplace,
        listing_id=listing_id,
    )
    if row is None:
        raise HTTPException(status_code=404, detail="Listing not found.")
    artist = body.artist or str(row.get("artist") or "") or None
    title = body.title or str(row.get("title") or "") or None
    media = body.media_type or str(row.get("media_type") or "") or None
    disc_count = (
        row.get("manual_disc_count")
        if row.get("manual_disc_count") not in (None, "")
        else row.get("effective_disc_count")
        if row.get("effective_disc_count") not in (None, "")
        else row.get("disc_count")
    )
    try:
        hits = search_user_catalog(
            DiscogsClient(timeout=10.0),
            artist=artist,
            title=title,
            query=body.query.strip(),
            listing_media=media,
            listing_disc_count=disc_count,
        )
    except DiscogsRateLimitError as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Discogs search failed: {exc}") from exc

    rows = [jsonable(hit) for hit in (hits or [])[:40] if isinstance(hit, dict)]
    return {"rows": rows, "total": len(rows), "query": body.query.strip()}


@router.post("/listings/{marketplace}/{listing_id}/discogs/apply")
def discogs_apply(
    marketplace: str,
    listing_id: str,
    body: DiscogsApplyBody,
    account: AccountContext = Depends(require_account),
) -> dict[str, Any]:
    """Use this Discogs release (Streamlit pressing match)."""
    row = load_review_listing(
        get_engine(),
        account_id=str(account.account_id),
        marketplace=marketplace,
        listing_id=listing_id,
    )
    if row is None:
        raise HTTPException(status_code=404, detail="Listing not found.")
    try:
        result = apply_release_choice(
            get_engine(),
            marketplace=marketplace,
            listing_id=listing_id,
            release_id=body.release_id,
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    # Mirror Streamlit: also write collector overrides so Review form fields
    # (catalog / media / region) update immediately after Use this.
    override_values: dict[str, Any] = {}
    catalog = str(result.get("catalog_number") or "").strip()
    if catalog:
        override_values["manual_catalog_number"] = catalog
    media = str(result.get("media_type") or "").strip()
    if media:
        override_values["manual_media_type"] = media
    region_raw = str(result.get("region") or result.get("country") or "").strip()
    region_folded = region_raw.casefold()
    if region_folded == "japan" or "japan" in region_folded:
        region = "Japan"
    elif "hong kong" in region_folded:
        region = "Hong Kong"
    elif "taiwan" in region_folded:
        region = "Taiwan"
    elif region_folded in {"us", "usa", "united states"}:
        region = "USA"
    elif region_folded in {"uk", "united kingdom"}:
        region = "UK"
    elif region_raw:
        region = region_raw
    else:
        region = ""
    if region:
        override_values["manual_region"] = region
        result = {**result, "region": region}
    disc_count = result.get("disc_count")
    if disc_count not in (None, ""):
        override_values["manual_disc_count"] = disc_count
    if override_values:
        try:
            save_collector_overrides(
                get_engine(),
                account_id=str(account.account_id),
                user_id=str(account.user_id),
                marketplace=marketplace,
                listing_id=listing_id,
                values=override_values,
            )
        except Exception:
            # Assignment already succeeded; form can still use `applied`.
            pass

    refreshed = load_review_listing(
        get_engine(),
        account_id=str(account.account_id),
        marketplace=marketplace,
        listing_id=listing_id,
    )
    listing = dict(refreshed or row)
    for key, value in (
        ("catalog_number", result.get("catalog_number")),
        ("manual_catalog_number", result.get("catalog_number")),
        ("media_type", result.get("media_type")),
        ("manual_media_type", result.get("media_type")),
        ("region", result.get("region")),
        ("manual_region", result.get("region")),
        ("discogs_thumb_url", result.get("discogs_thumb_url")),
        ("identity_status", result.get("identity_status") or "filled_manual"),
        ("pressing_id", result.get("pressing_id")),
    ):
        if value not in (None, "", ()):
            listing[key] = value
    return {
        "applied": jsonable(result),
        "listing": jsonable(listing),
    }


@router.get("/listings/{marketplace}/{listing_id}/insights")
def listing_insights(
    marketplace: str,
    listing_id: str,
    account: AccountContext = Depends(require_account),
) -> dict[str, Any]:
    """Condition / behavior / analysis / score snapshot for Insights curator."""
    row = load_review_listing(
        get_engine(),
        account_id=str(account.account_id),
        marketplace=marketplace,
        listing_id=listing_id,
    )
    if row is None:
        raise HTTPException(status_code=404, detail="Listing not found.")
    engine = get_engine()
    try:
        assignment = load_assignment(engine, marketplace, listing_id)
        grades = list_condition_grades(engine)
        condition = load_condition(engine, marketplace, listing_id)
        behavior = load_behavior(engine, marketplace, listing_id)
        analysis = load_analysis_input(engine, marketplace, listing_id)
        scores = load_score_snapshot(engine, marketplace, listing_id)
    except Exception as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    pressing_id = None
    if isinstance(assignment, dict):
        pressing_id = assignment.get("pressing_id")
    if pressing_id is None:
        pressing_id = row.get("pressing_id")
    return {
        "listing": jsonable(row),
        "pressing_id": pressing_id,
        "assignment": jsonable(assignment) if assignment else None,
        "condition_grades": [jsonable(grade) for grade in grades],
        "condition": jsonable(condition) if condition else None,
        "behavior": jsonable(behavior) if behavior else None,
        "analysis": jsonable(analysis) if analysis else None,
        "scores": jsonable(scores) if scores else None,
    }


@router.post("/listings/{marketplace}/{listing_id}/insights/condition")
def listing_insights_condition(
    marketplace: str,
    listing_id: str,
    body: ConditionSaveBody,
    account: AccountContext = Depends(require_account),
) -> dict[str, Any]:
    """Save normalized condition for one listing (Insights Condition tab)."""
    row = load_review_listing(
        get_engine(),
        account_id=str(account.account_id),
        marketplace=marketplace,
        listing_id=listing_id,
    )
    if row is None:
        raise HTTPException(status_code=404, detail="Listing not found.")
    try:
        save_condition(
            get_engine(),
            marketplace,
            listing_id,
            body.model_dump(),
        )
        saved = load_condition(get_engine(), marketplace, listing_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True, "condition": jsonable(saved) if saved else None}


@router.post("/listings/{marketplace}/{listing_id}/insights/behavior")
def listing_insights_behavior(
    marketplace: str,
    listing_id: str,
    body: BehaviorSaveBody,
    account: AccountContext = Depends(require_account),
) -> dict[str, Any]:
    """Save auction-behavior observation (Insights Auction behavior tab)."""
    row = load_review_listing(
        get_engine(),
        account_id=str(account.account_id),
        marketplace=marketplace,
        listing_id=listing_id,
    )
    if row is None:
        raise HTTPException(status_code=404, detail="Listing not found.")
    try:
        save_behavior(
            get_engine(),
            marketplace,
            listing_id,
            body.model_dump(),
        )
        saved = load_behavior(get_engine(), marketplace, listing_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True, "behavior": jsonable(saved) if saved else None}


@router.post("/listings/{marketplace}/{listing_id}/insights/analysis")
def listing_insights_analysis(
    marketplace: str,
    listing_id: str,
    body: AnalysisSaveBody,
    account: AccountContext = Depends(require_account),
) -> dict[str, Any]:
    """Save analysis / score inputs (Insights Scores tab)."""
    row = load_review_listing(
        get_engine(),
        account_id=str(account.account_id),
        marketplace=marketplace,
        listing_id=listing_id,
    )
    if row is None:
        raise HTTPException(status_code=404, detail="Listing not found.")
    try:
        save_analysis_input(
            get_engine(),
            marketplace,
            listing_id,
            body.model_dump(),
        )
        saved = load_analysis_input(get_engine(), marketplace, listing_id)
        scores = load_score_snapshot(get_engine(), marketplace, listing_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "ok": True,
        "analysis": jsonable(saved) if saved else None,
        "scores": jsonable(scores) if scores else None,
    }
