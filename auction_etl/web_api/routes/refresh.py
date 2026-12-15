"""Refresh job list / create / cancel for the React Refresh page."""

from __future__ import annotations

import csv
import io
import json
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response

from auction_etl.auth.context import AccountContext
from auction_etl.reporting.ingestion_activity import (
    LOCAL_ZONE,
    MARKETPLACES as ACTIVITY_MARKETPLACES,
    WINDOW_THIS_RUN,
    WINDOWS,
    filter_catalog_additions,
    ingestion_day_chart,
    load_recent_catalog_additions,
    week_counts,
)
from auction_etl.services.refresh_jobs import (
    create_refresh_job,
    get_latest_refresh_job,
    list_refresh_jobs,
    refresh_job_to_ui_status,
    request_refresh_job_cancel,
)
from auction_etl.web_api.auth_oidc import require_account
from auction_etl.web_api.db import get_engine
from auction_etl.web_api.serialize import jsonable

router = APIRouter(prefix="/api/refresh", tags=["refresh"])


def _parse_optional_ts(value: Any) -> datetime | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None


@router.get("/jobs")
def jobs(
    limit: int = Query(default=50, ge=1, le=200),
    account: AccountContext = Depends(require_account),
) -> dict[str, object]:
    try:
        rows = list_refresh_jobs(
            get_engine(),
            account_id=account.account_id,
            limit=limit,
        )
    except Exception as exc:  # schema may be absent in some local DBs
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    latest = None
    status = None
    try:
        latest = get_latest_refresh_job(
            get_engine(),
            account_id=account.account_id,
            include_events=False,
        )
        if latest is not None:
            status = refresh_job_to_ui_status(latest)
    except Exception:
        latest = None
        status = None
    return {
        "rows": [jsonable(row) for row in rows],
        "total": len(rows),
        "latest": jsonable(latest) if latest else None,
        "status": jsonable(status) if status else None,
    }


@router.get("/activity")
def activity(
    window: str = Query(default=WINDOW_THIS_RUN),
    account: AccountContext = Depends(require_account),
) -> dict[str, object]:
    """Catalog additions summary — Streamlit “What came in”."""
    if window not in WINDOWS:
        raise HTTPException(status_code=400, detail="Unknown ingestion window.")
    engine = get_engine()
    try:
        additions = load_recent_catalog_additions(
            engine,
            str(account.account_id),
        )
    except Exception as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    today = datetime.now(LOCAL_ZONE).date()
    this_week, previous_week = week_counts(additions, today=today)
    chart = ingestion_day_chart(additions, today=today)

    run_start = None
    run_end = None
    try:
        latest = get_latest_refresh_job(
            engine,
            account_id=account.account_id,
            include_events=False,
        )
        if latest is not None:
            run_start = _parse_optional_ts(latest.get("started_at"))
            run_end = _parse_optional_ts(latest.get("finished_at"))
    except Exception:
        latest = None

    selected = filter_catalog_additions(
        additions,
        window,
        today=today,
        run_start=run_start,
        run_end=run_end,
    )

    chart_columns = [
        label for label in ACTIVITY_MARKETPLACES if label in chart.columns
    ]
    chart_rows: list[dict[str, object]] = []
    if not chart.empty:
        for _, row in chart.iterrows():
            point: dict[str, object] = {"Day": str(row["Day"])}
            for label in chart_columns:
                point[label] = int(row.get(label) or 0)
            chart_rows.append(point)

    listing_rows: list[dict[str, object]] = []
    by_marketplace: list[dict[str, object]] = []
    if selected is not None and not selected.empty:
        local = selected.copy()
        created = local["created_at"].dt.tz_convert(LOCAL_ZONE)
        for marketplace, listing_id, title, catalog, added in zip(
            local["marketplace"],
            local["listing_id"],
            local["title"].fillna(""),
            local["catalog_number"].fillna(""),
            created.dt.strftime("%Y-%m-%d %H:%M"),
            strict=False,
        ):
            listing_rows.append(
                {
                    "marketplace": str(marketplace),
                    "listing_id": str(listing_id),
                    "title": str(title)[:120],
                    "catalog_number": str(catalog),
                    "added": str(added),
                }
            )
        # Platform breakdown for the selected intake window.
        label_counts: dict[str, int] = {label: 0 for label in ACTIVITY_MARKETPLACES}
        for marketplace in local["marketplace"]:
            text = str(marketplace or "").casefold()
            if text == "yahoo_auction":
                label_counts["Yahoo Auctions"] += 1
            elif text in {"yahoo_fleamarket", "yahoo_frima", "paypay_fleamarket"}:
                label_counts["Yahoo フリマ"] += 1
            elif text == "ebay":
                label_counts["eBay"] += 1
            elif text == "gripsweat":
                label_counts["Gripsweat"] += 1
            elif text == "buyee":
                label_counts["Buyee"] += 1
        by_marketplace = [
            {"marketplace": label, "count": count}
            for label, count in label_counts.items()
            if count > 0
        ]

    return {
        "windows": list(WINDOWS),
        "window": window,
        "this_week": int(this_week),
        "previous_week": int(previous_week),
        "chart_columns": chart_columns,
        "chart": chart_rows,
        "by_marketplace": by_marketplace,
        "rows": listing_rows,
        "total": len(listing_rows),
        "caption": (
            f"{len(listing_rows):,} listings in {window.lower()}. "
            "These are rows added to the catalog. "
            "A marketplace card can still count an updated listing "
            "that was already here."
        ),
    }


@router.get("/activity.csv")
def activity_csv(
    window: str = Query(default=WINDOW_THIS_RUN),
    account: AccountContext = Depends(require_account),
) -> Response:
    """Download catalog additions for the selected intake window as CSV."""
    payload = activity(window=window, account=account)
    rows = list(payload.get("rows") or [])
    buffer = io.StringIO()
    writer = csv.DictWriter(
        buffer,
        fieldnames=["marketplace", "listing_id", "title", "catalog_number", "added"],
        extrasaction="ignore",
        lineterminator="\n",
    )
    writer.writeheader()
    for row in rows:
        if isinstance(row, dict):
            writer.writerow(row)
    filename = f"refresh-additions-{window.replace(' ', '-').lower()}.csv"
    return Response(
        content=buffer.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/jobs/{job_id}.json")
def job_log(
    job_id: str,
    account: AccountContext = Depends(require_account),
) -> Response:
    """Download one refresh job payload (run log / status dump)."""
    try:
        rows = list_refresh_jobs(
            get_engine(),
            account_id=account.account_id,
            limit=200,
        )
    except Exception as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    match = next((row for row in rows if str(row.get("id") or "") == job_id), None)
    if match is None:
        # Fall back to latest with events when list row is thin.
        try:
            latest = get_latest_refresh_job(
                get_engine(),
                account_id=account.account_id,
                include_events=True,
            )
        except Exception as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        if latest is None or str(latest.get("id") or "") != job_id:
            raise HTTPException(status_code=404, detail="Job not found.")
        match = latest
    body = json.dumps(jsonable(match), indent=2, ensure_ascii=False) + "\n"
    return Response(
        content=body,
        media_type="application/json; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="refresh-job-{job_id}.json"'
        },
    )


@router.post("/jobs")
def start_job(
    account: AccountContext = Depends(require_account),
) -> dict[str, object]:
    try:
        job, created = create_refresh_job(
            get_engine(),
            account_id=account.account_id,
            requested_by_user_id=account.user_id,
            requested_by=account.email or "react-ui",
            trigger="react_ui",
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"created": created, "job": jsonable(job)}


@router.post("/jobs/{job_id}/cancel")
def cancel_job(
    job_id: str,
    account: AccountContext = Depends(require_account),
) -> dict[str, object]:
    try:
        job = request_refresh_job_cancel(get_engine(), job_id=job_id)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    # Ownership check: only cancel own jobs when account_id present.
    if str(job.get("account_id") or "") not in {
        "",
        str(account.account_id),
    }:
        raise HTTPException(status_code=404, detail="Job not found.")
    return {"job": jsonable(job)}
