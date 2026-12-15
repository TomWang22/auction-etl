"""Lightweight JSON summaries for migrated nav pages."""

from __future__ import annotations

from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Engine

PAGE_CATALOG: dict[str, dict[str, str]] = {
    "home": {
        "title": "Home",
        "description": "Start here — review sales, refresh marketplaces, or open your shelf.",
        "streamlit_path": "/Home",
    },
    "refresh": {
        "title": "Refresh marketplace sales",
        "description": "Latest durable refresh jobs for this account.",
        "streamlit_path": "/Ingest_New_Auctions",
    },
    "artists": {
        "title": "Artists to track",
        "description": "Artists marketplace refreshes currently search for.",
        "streamlit_path": "/Artists_to_Track",
    },
    "match": {
        "title": "Match new listings",
        "description": "New listings waiting for a pressing assignment.",
        "streamlit_path": "/New_Auction_Intake",
    },
    "completeness": {
        "title": "Check listing completeness",
        "description": "Listings compared against expected pressing contents.",
        "streamlit_path": "/Listing_Completeness_Review",
    },
    "sales-by-pressing": {
        "title": "Sales by pressing",
        "description": "Completed sales rolled up by catalog / pressing.",
        "streamlit_path": "/Pressing_Analytics",
    },
    "data-quality": {
        "title": "Data quality & readiness",
        "description": "Normalization readiness signals for reviewed listings.",
        "streamlit_path": "/Normalization_Readiness",
    },
    "completeness-history": {
        "title": "Completeness history",
        "description": "Historical completeness snapshot counts.",
        "streamlit_path": "/Completeness_History",
    },
    "refresh-history": {
        "title": "Refresh history & exports",
        "description": "Previous refresh job results.",
        "streamlit_path": "/Latest_Auction_Refresh",
    },
    "pressings": {
        "title": "Manage pressings",
        "description": "Pressing identity catalog size and recent rows.",
        "streamlit_path": "/Pressing_Reference_Catalog",
    },
    "pressing-contents": {
        "title": "Edit pressing contents",
        "description": "Expected component definitions for physical pressings.",
        "streamlit_path": "/Completeness_Reference",
    },
    "evidence": {
        "title": "Add pressing evidence",
        "description": "Evidence intake supporting pressing identity.",
        "streamlit_path": "/Evidence_Intake",
    },
    "evidence-bulk": {
        "title": "Review evidence in bulk",
        "description": "Bulk evidence and listing observations.",
        "streamlit_path": "/Evidence_and_Bulk_Observations",
    },
    "guided-workflow": {
        "title": "Guided pressing workflow",
        "description": "Cohort curation stages for pressing work.",
        "streamlit_path": "/Cohort_Curation_Wizard",
    },
    "normalize": {
        "title": "Normalize & clean data",
        "description": "Normalization workbench entry point.",
        "streamlit_path": "/Normalization_Workbench",
    },
    "scoring-rules": {
        "title": "Scoring rules",
        "description": "Deterministic verdict rules used for listings.",
        "streamlit_path": "/Deterministic_Verdict_Rules",
    },
    "media-rules": {
        "title": "Media rules & defaults",
        "description": "Media profile defaults for LP/CD/cassette and more.",
        "streamlit_path": "/Media_Profile_Admin",
    },
    "record-maintenance": {
        "title": "Advanced record maintenance",
        "description": "Low-level reference maintenance (admin).",
        "streamlit_path": "/Reference_Record_Admin",
    },
}


def _scalar(engine: Engine, sql: str, params: dict[str, Any] | None = None) -> int:
    try:
        with engine.connect() as connection:
            value = connection.execute(text(sql), params or {}).scalar()
        return int(value or 0)
    except Exception:
        return 0


def page_summary(
    engine: Engine,
    *,
    account_id: str,
    slug: str,
) -> dict[str, Any] | None:
    """Return title/description/stats/rows for one nav slug."""
    meta = PAGE_CATALOG.get(slug)
    if meta is None:
        return None

    stats: dict[str, Any] = {}
    rows: list[dict[str, Any]] = []

    if slug == "home":
        stats = {
            "visible_listings": _scalar(
                engine,
                """
                SELECT COUNT(*) FROM account.auction_listing
                WHERE account_id = CAST(:account_id AS uuid)
                """,
                {"account_id": account_id},
            ),
            "owned_copies": _scalar(
                engine,
                """
                SELECT COUNT(*) FROM warehouse.owned_copy
                WHERE account_id = CAST(:account_id AS uuid)
                """,
                {"account_id": account_id},
            ),
        }
    elif slug in {"refresh", "refresh-history"}:
        try:
            with engine.connect() as connection:
                result = connection.execute(
                    text(
                        """
                        SELECT id::text AS job_id, state, created_at, updated_at
                        FROM ops.refresh_job
                        WHERE account_id = CAST(:account_id AS uuid)
                        ORDER BY created_at DESC
                        LIMIT 25
                        """
                    ),
                    {"account_id": account_id},
                )
                for row in result.mappings():
                    rows.append(
                        {
                            "job_id": row["job_id"],
                            "state": row["state"],
                            "created_at": (
                                row["created_at"].isoformat()
                                if row["created_at"] is not None
                                else None
                            ),
                            "updated_at": (
                                row["updated_at"].isoformat()
                                if row["updated_at"] is not None
                                else None
                            ),
                        }
                    )
        except Exception:
            rows = []
        stats = {"jobs": len(rows)}
    elif slug == "artists":
        try:
            with engine.connect() as connection:
                result = connection.execute(
                    text(
                        """
                        SELECT
                            name AS artist_name,
                            enabled,
                            normalized_name
                        FROM account.tracked_artist
                        WHERE account_id = CAST(:account_id AS uuid)
                        ORDER BY name
                        LIMIT 200
                        """
                    ),
                    {"account_id": account_id},
                )
                rows = [dict(row) for row in result.mappings()]
        except Exception:
            rows = []
        stats = {"artists": len(rows)}
    elif slug == "match":
        stats = {
            "queue_rows": _scalar(
                engine,
                """
                SELECT COUNT(*) FROM system.new_auction_assignment_queue
                WHERE account_id = CAST(:account_id AS uuid)
                """,
                {"account_id": account_id},
            )
        }
    elif slug == "pressings":
        stats = {
            "pressings": _scalar(
                engine,
                "SELECT COUNT(*) FROM warehouse.pressing_identity",
            )
        }
        try:
            with engine.connect() as connection:
                result = connection.execute(
                    text(
                        """
                        SELECT
                            id AS pressing_id,
                            catalog_number,
                            label_name,
                            media_type,
                            release_year,
                            region
                        FROM warehouse.pressing_identity
                        ORDER BY id DESC
                        LIMIT 50
                        """
                    )
                )
                rows = [dict(row) for row in result.mappings()]
        except Exception:
            rows = []
    elif slug in {"completeness", "completeness-history"}:
        stats = {
            "snapshots": _scalar(
                engine,
                "SELECT COUNT(*) FROM system.listing_completeness_snapshot",
            )
        }
    elif slug == "sales-by-pressing":
        stats = {
            "assigned_sales": _scalar(
                engine,
                """
                SELECT COUNT(*) FROM warehouse.auction_pressing_assignment
                WHERE account_id = CAST(:account_id AS uuid)
                """,
                {"account_id": account_id},
            )
        }

    return {
        "slug": slug,
        "title": meta["title"],
        "description": meta["description"],
        "streamlit_path": meta.get("streamlit_path"),
        "stats": stats,
        "rows": rows,
    }
