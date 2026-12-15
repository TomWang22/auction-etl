"""Refresh job list / create / cancel for the React Refresh page."""

from __future__ import annotations

import csv
import io
import json
from datetime import date, datetime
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
from auction_etl.reporting.recent_ingestion import (
    CSVExportOptions,
    QueryFilters,
    REPORT_PRESETS,
    available_report_columns,
    connect,
    get_report_rows,
    write_formatted_csv,
)
from auction_etl.services.refresh_jobs import (
    create_refresh_job,
    get_latest_refresh_job,
    list_refresh_jobs,
    refresh_job_to_ui_status,
    request_refresh_job_cancel,
)
from auction_etl.web_api.auth_oidc import require_account
from auction_etl.web_api.config import get_settings
from auction_etl.web_api.db import get_engine
from auction_etl.web_api.serialize import jsonable

router = APIRouter(prefix="/api/refresh", tags=["refresh"])

_REPORT_FRIENDLY_HEADERS = {
    "marketplace": "Marketplace",
    "listing_id": "Listing ID",
    "first_seen_at": "First seen",
    "last_seen_at": "Last seen",
    "ended_at": "Auction ended",
    "seller": "Seller",
    "artist": "Artist",
    "title": "Title",
    "display_media_type": "Media type",
    "effective_catalog_number": "Catalog number",
    "effective_region": "Region",
    "effective_disc_count": "Disc count",
    "bid_count": "Bids",
    "final_price": "Final price",
    "shipping_price": "Shipping",
    "tax_amount": "Tax",
    "gross_price": "Gross price",
    "currency": "Currency",
    "effective_verdict": "Verdict",
    "effective_importance_score": "Importance",
    "auction_url": "Auction URL",
}

_DEFAULT_REPORT_MARKETPLACES = (
    "yahoo_auction",
    "yahoo_fleamarket",
    "ebay",
    "gripsweat",
    "buyee",
    "discogs",
)


def _parse_optional_date(value: str) -> date | None:
    raw = (value or "").strip()
    if not raw:
        return None
    try:
        return date.fromisoformat(raw)
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid date {raw!r}; use YYYY-MM-DD.",
        ) from exc


def _require_system_admin(account: AccountContext) -> None:
    if not account.is_system_admin:
        raise HTTPException(
            status_code=403,
            detail="Warehouse report export is system-admin only.",
        )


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


@router.get("/report/meta")
def report_meta(account: AccountContext = Depends(require_account)) -> dict[str, Any]:
    """Presets and selectable columns for the admin warehouse report."""
    _require_system_admin(account)
    try:
        with connect(get_settings().database_url) as connection:
            columns = list(available_report_columns(connection))
    except Exception as exc:
        raise HTTPException(
            status_code=503,
            detail=f"Could not load report columns: {exc}",
        ) from exc
    return {
        "presets": {name: list(fields) for name, fields in REPORT_PRESETS.items()},
        "columns": columns,
        "default_marketplaces": list(_DEFAULT_REPORT_MARKETPLACES),
        "friendly_headers": dict(_REPORT_FRIENDLY_HEADERS),
        "delimiters": [
            {"id": ",", "label": "Comma"},
            {"id": "\t", "label": "Tab"},
            {"id": ";", "label": "Semicolon"},
            {"id": "|", "label": "Pipe"},
        ],
        "quote_styles": ["minimal", "all", "nonnumeric", "none"],
        "date_formats": ["iso", "date", "us", "eu"],
    }


@router.get("/report.csv")
def report_csv(
    account: AccountContext = Depends(require_account),
    preset: str = Query(default="Historical sales"),
    columns: str = Query(default=""),
    marketplaces: str = Query(default=""),
    recent_days: int | None = Query(default=None, ge=1, le=3650),
    seller: str = Query(default=""),
    search: str = Query(default=""),
    added_from: str = Query(default=""),
    added_to: str = Query(default=""),
    ended_from: str = Query(default=""),
    ended_to: str = Query(default=""),
    limit: int = Query(default=5000, ge=1, le=100_000),
    delimiter: str = Query(default=","),
    quote_style: str = Query(default="minimal"),
    date_format: str = Query(default="iso"),
    decimal_places: int = Query(default=2, ge=0, le=8),
    include_bom: bool = Query(default=True),
    friendly_headers: bool = Query(default=True),
) -> Response:
    """Formatted warehouse collector-review CSV (system-admin only)."""
    _require_system_admin(account)
    preset_columns = REPORT_PRESETS.get(preset)
    if preset_columns is None:
        raise HTTPException(
            status_code=400,
            detail=f"Unknown preset {preset!r}.",
        )
    selected = [
        part.strip()
        for part in columns.split(",")
        if part.strip()
    ]
    # Force identity columns first, then remaining selected / preset fields.
    ordered: list[str] = []
    for required in ("marketplace", "listing_id"):
        if required not in ordered:
            ordered.append(required)
    for name in selected or list(preset_columns):
        if name not in ordered:
            ordered.append(name)
    if delimiter not in {",", "\t", ";", "|"}:
        raise HTTPException(status_code=400, detail="Unsupported delimiter.")
    if quote_style not in {"minimal", "all", "nonnumeric", "none"}:
        raise HTTPException(status_code=400, detail="Unsupported quote style.")
    if date_format not in {"iso", "date", "us", "eu"}:
        raise HTTPException(status_code=400, detail="Unsupported date format.")
    marketplace_tuple = tuple(
        part.strip()
        for part in marketplaces.split(",")
        if part.strip()
    ) or _DEFAULT_REPORT_MARKETPLACES
    filters = QueryFilters(
        marketplaces=marketplace_tuple,
        recent_days=recent_days,
        seller=seller.strip() or None,
        search=search.strip() or None,
        added_from=_parse_optional_date(added_from),
        added_to=_parse_optional_date(added_to),
        ended_from=_parse_optional_date(ended_from),
        ended_to=_parse_optional_date(ended_to),
        limit=limit,
    )
    try:
        with connect(get_settings().database_url) as connection:
            rows = get_report_rows(
                connection,
                columns=ordered,
                filters=filters,
            )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=503,
            detail=f"Report query failed: {exc}",
        ) from exc
    payload = write_formatted_csv(
        rows,
        columns=ordered,
        options=CSVExportOptions(
            delimiter=delimiter,
            quote_style=quote_style,
            include_bom=include_bom,
            date_format=date_format,
            decimal_places=decimal_places,
        ),
        header_aliases=_REPORT_FRIENDLY_HEADERS if friendly_headers else None,
    )
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    extension = "tsv" if delimiter == "\t" else "csv"
    filename = f"auction-report-{stamp}.{extension}"
    return Response(
        content=payload,
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "X-Export-Rows": str(len(rows)),
            "X-Export-Preset": preset,
            "X-Export-Columns": str(len(ordered)),
        },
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
