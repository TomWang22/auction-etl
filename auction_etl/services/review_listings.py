"""Account-scoped review listing reads/writes for the React API.

Mirrors the Streamlit Review loader paths without importing Streamlit.
No schema changes — reads existing warehouse views only.
"""

from __future__ import annotations

import csv
import io
import math
import re
from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.engine import Engine

from auction_etl.classifiers.media import classify_media_details
from auction_etl.services.account_scope import account_transaction
from auction_etl.services.discogs_identity import (
    canonical_artist_display,
    listing_search_artist,
)
from auction_etl.services.tracked_listing_scope import (
    enabled_tracked_artist_names,
    listing_belongs_to_tracked_artists,
    tracked_artist_sql_presence_clause,
)

_SAFE_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

# Account-scoped collector overrides. The warehouse.auction_collector_effective
# view only joins account_id IS NULL (legacy shared), so React/Streamlit Phase D
# writes are invisible until we overlay these onto each review row.
_ACCOUNT_COLLECTOR_OVERLAY_COLUMNS = (
    "manual_catalog_number",
    "manual_region",
    "manual_media_type",
    "manual_disc_count",
    "manual_bulk_lot",
    "manual_obi",
    "manual_insert_present",
    "manual_poster_present",
    "manual_rental",
    "manual_sticker",
    "manual_promo",
    "manual_sealed",
    "manual_reissue",
    "manual_first_press",
    "manual_importance_score",
    "manual_verdict",
    "manual_condition_media",
    "manual_condition_cover",
    "manual_completeness_notes",
    "manual_collector_notes",
    "updated_at",
)

# Grid payload only — full row available via load_review_listing detail.
LIST_GRID_COLUMNS = (
    "marketplace",
    "listing_id",
    "title",
    "artist",
    "seller",
    "auction_url",
    "image_url",
    "discogs_thumb_url",
    "identity_status",
    "auction_format",
    "opening_at",
    "ended_at",
    "created_at",
    "start_price_usd",
    "final_price_usd",
    "tax_usd",
    "gross_price_usd",
    "buyout_price_usd",
    "bid_count",
    "media_type",
    "catalog_number",
    "condition_media",
    "condition_cover",
    "pressing_id",
)

LISTING_COLUMNS = LIST_GRID_COLUMNS


def _quote_ident(name: str) -> str:
    if not _SAFE_IDENT.fullmatch(name):
        raise ValueError(f"Unsafe SQL identifier: {name!r}")
    return f'"{name}"'


def _overlay_account_collector(
    engine: Engine,
    *,
    account_id: str,
    rows: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Replace view (NULL-account) collector fields with this account's overrides."""
    if not rows:
        return rows
    pairs: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for row in rows:
        marketplace = str(row.get("marketplace") or "").strip()
        listing_id = str(row.get("listing_id") or "").strip()
        if not marketplace or not listing_id:
            continue
        key = (marketplace.casefold(), listing_id)
        if key in seen:
            continue
        seen.add(key)
        pairs.append((marketplace, listing_id))
    if not pairs:
        return rows

    collector_columns = set(relation_columns(engine, "warehouse", "auction_collector"))
    overlay_cols = [
        name for name in _ACCOUNT_COLLECTOR_OVERLAY_COLUMNS if name in collector_columns
    ]
    if not overlay_cols:
        return rows

    select_sql = ", ".join(_quote_ident(name) for name in overlay_cols)
    values_sql = ", ".join(
        f"(CAST(:m{i} AS text), CAST(:l{i} AS text))" for i in range(len(pairs))
    )
    params: dict[str, Any] = {"account_id": account_id}
    for index, (marketplace, listing_id) in enumerate(pairs):
        params[f"m{index}"] = marketplace
        params[f"l{index}"] = listing_id

    with engine.connect() as connection:
        fetched = connection.execute(
            text(
                f"""
                SELECT
                    marketplace,
                    listing_id,
                    {select_sql}
                FROM warehouse.auction_collector
                WHERE account_id = CAST(:account_id AS uuid)
                  AND (marketplace::text, listing_id::text) IN (
                    VALUES {values_sql}
                  )
                """
            ),
            params,
        ).mappings().all()

    by_identity: dict[tuple[str, str], dict[str, Any]] = {}
    for raw in fetched:
        key = (
            str(raw.get("marketplace") or "").casefold(),
            str(raw.get("listing_id") or ""),
        )
        by_identity[key] = dict(raw)

    for row in rows:
        key = (
            str(row.get("marketplace") or "").casefold(),
            str(row.get("listing_id") or ""),
        )
        overlay = by_identity.get(key)
        if not overlay:
            continue
        for name in overlay_cols:
            if name == "updated_at":
                row["collector_updated_at"] = _jsonable(overlay.get(name))
                continue
            row[name] = _jsonable(overlay.get(name))
        # Prefer account manual grades/flags as effective for form reload.
        if overlay.get("manual_condition_media") is not None:
            row["effective_condition_media"] = _jsonable(
                overlay.get("manual_condition_media")
            )
        if overlay.get("manual_condition_cover") is not None:
            row["effective_condition_cover"] = _jsonable(
                overlay.get("manual_condition_cover")
            )
        if overlay.get("manual_insert_present") is not None:
            row["effective_insert_present"] = _jsonable(
                overlay.get("manual_insert_present")
            )
        if overlay.get("manual_poster_present") is not None:
            row["effective_poster_present"] = _jsonable(
                overlay.get("manual_poster_present")
            )
        if overlay.get("manual_obi") is not None:
            row["effective_obi"] = _jsonable(overlay.get("manual_obi"))
        if overlay.get("manual_sealed") is not None:
            row["effective_sealed"] = _jsonable(overlay.get("manual_sealed"))
        if overlay.get("manual_rental") is not None:
            row["effective_rental"] = _jsonable(overlay.get("manual_rental"))
        if overlay.get("manual_sticker") is not None:
            row["effective_sticker"] = _jsonable(overlay.get("manual_sticker"))
        if overlay.get("manual_region") is not None:
            row["effective_region"] = _jsonable(overlay.get("manual_region"))
            row["region"] = _jsonable(overlay.get("manual_region"))
        if overlay.get("manual_catalog_number") is not None:
            row["effective_catalog_number"] = _jsonable(
                overlay.get("manual_catalog_number")
            )
            row["catalog_number"] = _jsonable(overlay.get("manual_catalog_number"))
        if overlay.get("manual_media_type") is not None:
            row["effective_media_type"] = _jsonable(overlay.get("manual_media_type"))
    return rows


def _attach_review_progress(rows: list[dict[str, Any]]) -> None:
    """Streamlit Status glyphs: ✎ edited, ✓ processed/matched."""
    try:
        from app.collector_review_support import review_progress
    except Exception:
        for row in rows:
            row.setdefault("recent_change_display", "")
            row.setdefault("review_progress", "")
            row.setdefault("recent_change_detail", "")
        return
    for row in rows:
        glyph, label, detail = review_progress(row)
        row["recent_change_display"] = glyph
        row["review_progress"] = label or row.get("review_progress") or ""
        row["recent_change_detail"] = detail


_LOT_DISPLAY_FROM_BASE = {
    "LP": "LP_BULK_LOT",
    "LP_BOX_SET": "LP_BULK_LOT",
    "SINGLE_12_INCH": "LP_BULK_LOT",
    "12_INCH_SINGLE": "LP_BULK_LOT",
    "VINYL": "LP_BULK_LOT",
    "CD": "CD_BULK_LOT",
    "CD_BOX_SET": "CD_BULK_LOT",
    "CD_SINGLE_8CM": "CD_BULK_LOT",
    "SHM_CD": "CD_BULK_LOT",
    "SACD": "CD_BULK_LOT",
    "BLU_SPEC_CD": "CD_BULK_LOT",
    "EP_7_INCH": "EP_BULK_LOT",
    "EP": "EP_BULK_LOT",
    "CASSETTE": "CASSETTE_BULK_LOT",
    "CASSETTE_BOX_SET": "CASSETTE_BULK_LOT",
    "MAGAZINE": "MAGAZINE_BULK_LOT",
    "MIXED_MEDIA": "MIXED_BULK_LOT",
}


def _coalesce_media_type(row: dict[str, Any]) -> str:
    for key in ("manual_media_type", "effective_media_type", "media_type"):
        text = str(row.get(key) or "").strip()
        if text:
            return text
    return ""


def _row_is_lot(row: dict[str, Any]) -> bool:
    for key in ("effective_bulk_lot", "bulk_lot", "manual_bulk_lot"):
        value = row.get(key)
        if value is True or str(value).strip().lower() in {"true", "t", "1", "yes"}:
            return True
    media = _coalesce_media_type(row).upper()
    return "LOT" in media or "BULK" in media


def _title_media_hint(title: object) -> str:
    """Streamlit title_classification media format from listing title."""
    text = str(title or "").strip()
    if not text:
        return ""
    try:
        details = classify_media_details(text)
    except Exception:
        return ""
    return str(getattr(details, "format", None) or "").strip()


def _display_media_for_row(row: dict[str, Any]) -> str:
    """Streamlit-ish media_display: lot-flagged singles show as * lot codes."""
    media = _coalesce_media_type(row)
    upper = media.upper().replace(" ", "_").replace("-", "_")
    is_lot = _row_is_lot(row)
    if not is_lot:
        # Still fill blank non-lot media from the title when the classifier knows.
        if upper:
            return media
        hinted = _title_media_hint(row.get("title"))
        return hinted or media
    if "LOT" in upper or "BULK" in upper:
        return upper or "BULK_LOT"
    mapped = _LOT_DISPLAY_FROM_BASE.get(upper)
    if mapped:
        return mapped
    # Blank / odd warehouse media: invent the lot code from the title (Streamlit).
    hint = _title_media_hint(row.get("title")).upper().replace(" ", "_").replace("-", "_")
    if hint:
        mapped_hint = _LOT_DISPLAY_FROM_BASE.get(hint)
        if mapped_hint:
            return mapped_hint
        if "LOT" in hint or "BULK" in hint:
            return hint
        if hint in {"PRINT", "PHOTO", "PHOTOBOOK", "MAGAZINE"}:
            return "MAGAZINE_BULK_LOT" if hint == "MAGAZINE" else hint
    if not upper:
        return "BULK_LOT"
    # Paper / odd formats stay readable but keep the raw code for labels.
    return upper


def _display_artist_for_row(
    *,
    title: object,
    artist: object,
    tracked_names: tuple[str, ...] = (),
) -> str:
    """Prefer stored/effective artist, then safe title/tracked inference."""
    stored = canonical_artist_display(artist) or str(artist or "").strip()
    if stored:
        return stored
    title_text = str(title or "").strip()
    if not title_text:
        return ""
    # Tracked match first — rejects near-miss surnames (e.g. Goro Yamaguchi).
    for name in tracked_names:
        if listing_belongs_to_tracked_artists(
            title=title_text,
            artist="",
            tracked_names=(name,),
        ):
            return canonical_artist_display(name) or name
    inferred = listing_search_artist(None, title_text)
    if not inferred:
        return ""
    display = canonical_artist_display(inferred, known_only=True) or inferred
    if tracked_names:
        # Require title-side membership; do not trust inferred artist alone
        # (listing_search_artist can map "Goro Yamaguchi" → Momoe).
        if not listing_belongs_to_tracked_artists(
            title=title_text,
            artist="",
            tracked_names=tracked_names,
        ):
            return ""
    return display


def _jsonable(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
            return None
        return value
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, (bytes, memoryview)):
        return None
    return str(value)


def resolve_review_relation(engine: Engine) -> str:
    """Prefer auction_collector_review, then effective, then auction."""
    with engine.connect() as connection:
        review_view, effective_view = connection.execute(
            text(
                """
                SELECT
                    to_regclass('warehouse.auction_collector_review'),
                    to_regclass('warehouse.auction_collector_effective')
                """
            )
        ).one()
    if review_view:
        return "warehouse.auction_collector_review"
    if effective_view:
        return "warehouse.auction_collector_effective"
    return "warehouse.auction"


def relation_columns(
    engine: Engine,
    schema_name: str,
    relation_name: str,
) -> tuple[str, ...]:
    with engine.connect() as connection:
        rows = connection.execute(
            text(
                """
                SELECT column_name
                FROM information_schema.columns
                WHERE table_schema = :schema_name
                  AND table_name = :relation_name
                ORDER BY ordinal_position
                """
            ),
            {"schema_name": schema_name, "relation_name": relation_name},
        ).scalars()
        return tuple(rows)


def _tab_predicate(tab: str) -> str:
    """Extra WHERE fragments for Review tabs (best-effort on available cols)."""
    normalized = (tab or "recent").strip().lower()
    if normalized == "history":
        return " AND r.ended_at IS NOT NULL "
    if normalized == "pressing_groups":
        return """
          AND (
            r.pressing_id IS NOT NULL
            OR NULLIF(btrim(COALESCE(r.catalog_number::text, '')), '') IS NOT NULL
          )
        """
    if normalized == "data_status":
        # Listings with no collector verdict/notes yet (Streamlit "Data status" work queue).
        return """
          AND NOT EXISTS (
            SELECT 1
            FROM warehouse.auction_collector AS ac
            WHERE ac.marketplace = r.marketplace
              AND ac.listing_id = r.listing_id
              AND (
                ac.manual_verdict IS NOT NULL
                OR NULLIF(btrim(COALESCE(ac.manual_collector_notes, '')), '') IS NOT NULL
              )
          )
        """
    if normalized == "insights":
        return """
          AND COALESCE(r.final_price_usd, r.gross_price_usd, 0) > 0
        """
    # recent — prefer recently ended / ingested
    return ""


def _bulk_lot_sql(review_cols: set[str]) -> str:
    """Streamlit job-lot mark: warehouse bulk flags, not media_type text."""
    parts: list[str] = []
    if "effective_bulk_lot" in review_cols:
        parts.append("COALESCE(r.effective_bulk_lot, FALSE) IS TRUE")
    if "bulk_lot" in review_cols:
        parts.append("COALESCE(r.bulk_lot, FALSE) IS TRUE")
    if "manual_bulk_lot" in review_cols:
        parts.append("COALESCE(r.manual_bulk_lot, FALSE) IS TRUE")
    if "media_type" in review_cols:
        parts.append(
            """
              (
                upper(btrim(COALESCE(r.media_type::text, ''))) LIKE '%LOT%'
                OR upper(btrim(COALESCE(r.media_type::text, ''))) LIKE '%BULK%'
                OR upper(btrim(COALESCE(r.manual_media_type::text, ''))) LIKE '%LOT%'
                OR upper(btrim(COALESCE(r.manual_media_type::text, ''))) LIKE '%BULK%'
              )
            """
            if "manual_media_type" in review_cols
            else """
              (
                upper(btrim(COALESCE(r.media_type::text, ''))) LIKE '%LOT%'
                OR upper(btrim(COALESCE(r.media_type::text, ''))) LIKE '%BULK%'
              )
            """
        )
    if not parts:
        return "FALSE"
    return "(" + " OR ".join(parts) + ")"


def _identity_pile_predicate(pile: str, review_cols: set[str]) -> str:
    """Filter by Streamlit-style identity pile using identity_status when present."""
    normalized = (pile or "all").strip().lower()
    if normalized in {"", "all"}:
        return ""
    lot_sql = _bulk_lot_sql(review_cols)
    if normalized in {"lots", "lot", "bulk"}:
        return f" AND {lot_sql} "
    if "identity_status" not in review_cols:
        return ""
    if normalized == "matched":
        return f"""
          AND NOT {lot_sql}
          AND lower(COALESCE(r.identity_status::text, '')) IN (
            'matched', 'filled_auto', 'filled_manual', 'confirmed'
          )
        """
    if normalized in {"need_decision", "need a decision", "decision"}:
        return f"""
          AND NOT {lot_sql}
          AND lower(COALESCE(r.identity_status::text, '')) IN (
            'need_decision', 'needs_decision', 'review', 'ambiguous'
          )
        """
    if normalized == "unmatched":
        return f"""
          AND NOT {lot_sql}
          AND (
            r.identity_status IS NULL
            OR btrim(COALESCE(r.identity_status::text, '')) = ''
            OR lower(COALESCE(r.identity_status::text, '')) IN (
              'unmatched', 'unknown', 'new'
            )
          )
        """
    return ""


# Columns review_progress / lot_fields_still_open read (Streamlit parity).
_LOT_PROGRESS_COLUMNS = (
    "title",
    "identity_status",
    "media_type",
    "manual_media_type",
    "manual_disc_count",
    "manual_condition_media",
    "manual_verdict",
    "manual_bulk_lot",
    "manual_lot_piece_count",
    "lot_piece_count",
    "effective_media_type",
    "effective_disc_count",
    "effective_condition_media",
    "effective_verdict",
    "effective_bulk_lot",
    "bulk_lot",
    "condition_media",
    "seller_report_text",
    "collector_updated_at",
    "identity_status_changed_at",
    "identity_filled_at",
    "seller_report_updated_at",
)

# Drop only bulk-lot SQL helpers from the grid payload. Keep account manual_* /
# effective_* / collector_updated_at so Status glyphs and the editor stay honest.
_LOT_PROGRESS_HELPER_KEYS = frozenset(
    {
        "manual_lot_piece_count",
        "lot_piece_count",
        "seller_report_text",
        "bulk_lot",
        "effective_bulk_lot",
        "manual_bulk_lot",
    }
)


def _normalize_lot_progress(value: str) -> str:
    """Map API / UI ids onto Streamlit progress labels."""
    raw = (value or "").strip()
    lowered = raw.casefold()
    if lowered in {"", "all", "all lots", "lot_progress_all"}:
        return "All"
    if lowered in {"not_done", "not done", "not-done"}:
        return "Not done"
    if lowered in {"processed", "touched"}:
        return "Processed"
    if lowered == "adjusted":
        return "All"
    return raw


def _row_lot_progress_label(row: dict[str, Any]) -> str:
    """Streamlit review_progress label for a bulk lot row."""
    from app.collector_review_support import (
        PROGRESS_NOT_DONE,
        PROGRESS_PROCESSED,
        PROGRESS_TOUCHED,
        review_progress,
    )

    payload = dict(row)
    payload["job_lot"] = True
    _glyph, label, _detail = review_progress(payload)
    if label == PROGRESS_TOUCHED:
        return PROGRESS_PROCESSED
    if label:
        return str(label)
    return PROGRESS_NOT_DONE


def _lot_progress_matches(label: str, wanted: str) -> bool:
    if wanted in {"", "All"}:
        return True
    if wanted == "Processed":
        return label in {"Processed", "Touched"}
    return label == wanted


def _append_progress_select(
    select_parts: list[str],
    review_cols: set[str],
) -> None:
    """Ensure lot-progress helper columns are present on the SELECT list."""
    already = {part.strip().split()[-1].strip('"') for part in select_parts}
    # crude: also catch bare r.col references
    joined = "\n".join(select_parts)
    for column_name in _LOT_PROGRESS_COLUMNS:
        if column_name not in review_cols:
            continue
        if f"r.{column_name}" in joined or f'r."{column_name}"' in joined:
            continue
        if column_name in already:
            continue
        select_parts.append(f"r.{_quote_ident(column_name)}")


_LOT_FORMAT_MEDIA = {
    "LP": "LP_BULK_LOT",
    "CD": "CD_BULK_LOT",
    "EP": "EP_BULK_LOT",
    "Cassette": "CASSETTE_BULK_LOT",
    "Magazine": "MAGAZINE_BULK_LOT",
    "Mixed": "MIXED_BULK_LOT",
}

_LOT_FORMAT_MEDIA_SETS = {
    "LP": ("LP", "LP_BOX_SET", "SINGLE_12_INCH", "12_INCH_SINGLE", "LP_BULK_LOT"),
    "CD": (
        "CD",
        "CD_BOX_SET",
        "CD_SINGLE_8CM",
        "SHM_CD",
        "SACD",
        "BLU_SPEC_CD",
        "CD_BULK_LOT",
    ),
    "EP": ("EP_7_INCH", "EP", "EP_BULK_LOT"),
    "Cassette": ("CASSETTE", "CASSETTE_BOX_SET", "CASSETTE_BULK_LOT"),
    "Magazine": ("MAGAZINE", "MAGAZINE_BULK_LOT"),
    "Mixed": ("MIXED_MEDIA", "MIXED_BULK_LOT", "BULK_LOT"),
}


def _extra_filter_sql(
    *,
    review_cols: set[str],
    params: dict[str, Any],
    seller: str = "",
    media_type: str = "",
    media_group: str = "",
    lot_format: str = "",
    sale_type: str = "",
    verdict: str = "",
    purchase: str = "",
    recent_only: bool = False,
    activity_from: str = "",
    activity_through: str = "",
    enable_price: bool = False,
    price_basis: str = "USD normalized total",
    min_price: float | None = None,
    max_price: float | None = None,
) -> str:
    """SQL fragments for Streamlit-like Review sidebar filters."""
    clauses: list[str] = []

    if seller.strip() and "seller" in review_cols:
        clauses.append(" AND COALESCE(r.seller, '') ILIKE :seller ")
        params["seller"] = f"%{seller.strip()}%"

    lot_sql = _bulk_lot_sql(review_cols)

    if media_type.strip() and media_type.strip().lower() != "all" and "media_type" in review_cols:
        media_value = media_type.strip()
        if media_value.upper() == "BULK_LOT":
            clauses.append(f" AND {lot_sql} ")
        else:
            clauses.append(
                " AND lower(btrim(COALESCE(r.media_type::text, ''))) = lower(btrim(:media_type)) "
            )
            params["media_type"] = media_value

    group = (media_group or "").strip().lower()
    if group and group not in {"", "everything"}:
        # Keep media chips aligned with Streamlit MEDIA_* sets + bulk_lot flag.
        if group in {"all music", "all"}:
            clauses.append(
                f"""
                  AND NOT {lot_sql}
                  AND (
                    btrim(COALESCE(r.media_type::text, '')) = ''
                    OR upper(btrim(COALESCE(r.media_type::text, ''))) IN (
                      'LP', 'LP_BOX_SET', 'EP_7_INCH', 'SINGLE_12_INCH', '12_INCH_SINGLE',
                      'CD', 'CD_BOX_SET', 'CD_SINGLE_8CM', 'SHM_CD', 'SACD', 'BLU_SPEC_CD',
                      'CASSETTE', 'CASSETTE_BOX_SET', 'REEL_TO_REEL', 'MIXED_MEDIA', 'VINYL'
                    )
                  )
                """
            )
        elif group == "lp":
            clauses.append(
                f"""
                  AND NOT {lot_sql}
                  AND upper(btrim(COALESCE(r.media_type::text, ''))) IN (
                    'LP', 'LP_BOX_SET', 'SINGLE_12_INCH', '12_INCH_SINGLE'
                  )
                """
            )
        elif group == "cd":
            clauses.append(
                f"""
                  AND NOT {lot_sql}
                  AND upper(btrim(COALESCE(r.media_type::text, ''))) IN (
                    'CD', 'CD_BOX_SET', 'CD_SINGLE_8CM', 'SHM_CD', 'SACD', 'BLU_SPEC_CD'
                  )
                """
            )
        elif group == "cassette":
            clauses.append(
                f"""
                  AND NOT {lot_sql}
                  AND upper(btrim(COALESCE(r.media_type::text, ''))) IN (
                    'CASSETTE', 'CASSETTE_BOX_SET'
                  )
                """
            )
        elif group in {'7"', "7inch", "7-inch", "ep"}:
            clauses.append(
                f"""
                  AND NOT {lot_sql}
                  AND upper(btrim(COALESCE(r.media_type::text, ''))) IN (
                    'EP_7_INCH'
                  )
                """
            )
        elif group in {"lots", "lot"}:
            clauses.append(f" AND {lot_sql} ")
        elif group == "magazines":
            clauses.append(
                f"""
                  AND NOT {lot_sql}
                  AND upper(btrim(COALESCE(r.media_type::text, ''))) = 'MAGAZINE'
                """
            )

    lot_kind = (lot_format or "").strip()
    if lot_kind and lot_kind.lower() not in {"", "all"}:
        media_set = _LOT_FORMAT_MEDIA_SETS.get(lot_kind)
        if media_set and "media_type" in review_cols:
            placeholders = ", ".join(f"'{value}'" for value in media_set)
            clauses.append(
                f" AND upper(btrim(COALESCE(r.media_type::text, ''))) IN ({placeholders}) "
            )
        elif "lot_format" in review_cols:
            clauses.append(
                " AND lower(btrim(COALESCE(r.lot_format::text, ''))) = lower(btrim(:lot_format)) "
            )
            params["lot_format"] = lot_kind

    if sale_type.strip() and sale_type.strip().lower() != "all":
        sale_col = None
        for candidate in ("sale_type", "auction_format", "listing_type"):
            if candidate in review_cols:
                sale_col = candidate
                break
        if sale_col is not None:
            clauses.append(
                f" AND lower(btrim(COALESCE(r.{_quote_ident(sale_col)}::text, ''))) = lower(btrim(:sale_type)) "
            )
            params["sale_type"] = sale_type.strip()

    if verdict.strip() and verdict.strip().lower() != "all":
        verdict_col = None
        for candidate in ("manual_verdict", "verdict", "review_status"):
            if candidate in review_cols:
                verdict_col = candidate
                break
        if verdict_col is not None:
            clauses.append(
                f" AND lower(btrim(COALESCE(r.{_quote_ident(verdict_col)}::text, ''))) = lower(btrim(:verdict)) "
            )
            params["verdict"] = verdict.strip()

    purchase_norm = purchase.strip().lower()
    if purchase_norm in {"in collection", "not in collection"}:
        for candidate in ("in_collection", "purchased", "is_purchased"):
            if candidate not in review_cols:
                continue
            if purchase_norm == "in collection":
                clauses.append(
                    f" AND COALESCE(r.{_quote_ident(candidate)}, FALSE) IS TRUE "
                )
            else:
                clauses.append(
                    f" AND COALESCE(r.{_quote_ident(candidate)}, FALSE) IS NOT TRUE "
                )
            break

    activity_col = None
    for candidate in ("ended_at", "created_at", "opening_at"):
        if candidate in review_cols:
            activity_col = candidate
            break
    if recent_only and activity_col is not None:
        clauses.append(
            f" AND r.{_quote_ident(activity_col)} >= (now() - INTERVAL '14 days') "
        )
    if activity_from.strip() and activity_col is not None:
        clauses.append(
            f" AND r.{_quote_ident(activity_col)}::date >= CAST(:activity_from AS date) "
        )
        params["activity_from"] = activity_from.strip()
    if activity_through.strip() and activity_col is not None:
        clauses.append(
            f" AND r.{_quote_ident(activity_col)}::date <= CAST(:activity_through AS date) "
        )
        params["activity_through"] = activity_through.strip()

    if enable_price:
        price_map = {
            "USD normalized total": "gross_price_usd",
            "Local total": "gross_price_local",
            "USD hammer before tax": "final_price_usd",
            "Local hammer before tax": "final_price_local",
        }
        price_col = price_map.get(price_basis, "gross_price_usd")
        if price_col not in review_cols:
            for fallback in (
                "gross_price_usd",
                "final_price_usd",
                "start_price_usd",
                "buyout_price_usd",
            ):
                if fallback in review_cols:
                    price_col = fallback
                    break
            else:
                price_col = ""
        if price_col:
            if min_price is not None:
                clauses.append(
                    f" AND COALESCE(r.{_quote_ident(price_col)}, 0) >= :min_price "
                )
                params["min_price"] = float(min_price)
            if max_price is not None:
                clauses.append(
                    f" AND COALESCE(r.{_quote_ident(price_col)}, 0) <= :max_price "
                )
                params["max_price"] = float(max_price)

    return "".join(clauses)


def load_review_listings(
    engine: Engine,
    *,
    account_id: str,
    limit: int = 100,
    offset: int = 0,
    tab: str = "recent",
    q: str = "",
    marketplace: str = "",
    identity_pile: str = "all",
    seller: str = "",
    media_type: str = "",
    media_group: str = "",
    lot_format: str = "",
    lot_progress: str = "",
    sale_type: str = "",
    verdict: str = "",
    purchase: str = "",
    recent_only: bool = False,
    activity_from: str = "",
    activity_through: str = "",
    enable_price: bool = False,
    price_basis: str = "USD normalized total",
    min_price: float | None = None,
    max_price: float | None = None,
    export: bool = False,
) -> dict[str, Any]:
    """Paginated review rows visible to the account."""
    cap = 5000 if export else 500
    limit = max(1, min(int(limit), cap))
    offset = max(0, int(offset))
    progress_wanted = _normalize_lot_progress(lot_progress)
    progress_filter = progress_wanted not in {"", "All"}
    # Lot-progress piles only apply inside the Lots media view.
    if progress_filter and (media_group or "").strip().lower() not in {"lots", "lot"}:
        media_group = "Lots"
    relation = resolve_review_relation(engine)
    collector_columns = set(relation_columns(engine, "warehouse", "auction_collector"))
    if "account_id" not in collector_columns:
        raise RuntimeError(
            "Phase D account scoping is not installed for warehouse.auction_collector."
        )

    # Discover which grid columns exist on this relation (views differ).
    schema_name, relation_name = relation.split(".", 1)
    review_cols = set(relation_columns(engine, schema_name, relation_name))
    select_parts: list[str] = []
    for column_name in LIST_GRID_COLUMNS:
        if column_name == "artist":
            # Streamlit Review coalesces effective_artist → artist for display.
            if "effective_artist" in review_cols and "artist" in review_cols:
                select_parts.append(
                    """
                    NULLIF(
                      btrim(
                        COALESCE(
                          NULLIF(btrim(COALESCE(r.effective_artist::text, '')), ''),
                          NULLIF(btrim(COALESCE(r.artist::text, '')), '')
                        )
                      ),
                      ''
                    ) AS artist
                    """
                )
            elif "effective_artist" in review_cols:
                select_parts.append(
                    "NULLIF(btrim(COALESCE(r.effective_artist::text, '')), '') AS artist"
                )
            elif "artist" in review_cols:
                select_parts.append(f"r.{_quote_ident(column_name)}")
            continue
        if column_name == "media_type":
            # Keep raw + effective fields so lot-aware display can rewrite media_type.
            if "media_type" in review_cols:
                select_parts.append("r.media_type")
            if "effective_media_type" in review_cols:
                select_parts.append("r.effective_media_type")
            if "manual_media_type" in review_cols:
                select_parts.append("r.manual_media_type")
            for flag in ("effective_bulk_lot", "bulk_lot", "manual_bulk_lot"):
                if flag in review_cols:
                    select_parts.append(f"r.{_quote_ident(flag)}")
            continue
        if column_name in review_cols:
            select_parts.append(f"r.{_quote_ident(column_name)}")
    if not select_parts:
        select_parts = ["r.marketplace", "r.listing_id", "r.title"]
    if progress_filter or (media_group or "").strip().lower() in {"lots", "lot"}:
        _append_progress_select(select_parts, review_cols)
    select_sql = ",\n            ".join(select_parts)

    tracked_names = enabled_tracked_artist_names(engine, account_id=account_id)
    tracked_sql, tracked_params = tracked_artist_sql_presence_clause(tracked_names)

    search_sql = ""
    marketplace_sql = ""
    # Progress filter needs the full candidate set before LIMIT/OFFSET.
    fetch_limit = 5000 if progress_filter else limit
    fetch_offset = 0 if progress_filter else offset
    params: dict[str, Any] = {
        "account_id": account_id,
        "limit": fetch_limit,
        "offset": fetch_offset,
        **tracked_params,
    }
    if q.strip():
        seller_search = " OR COALESCE(r.seller, '') ILIKE :q " if "seller" in review_cols else ""
        artist_search = ""
        if "artist" in review_cols:
            artist_search += " OR COALESCE(r.artist::text, '') ILIKE :q "
        if "effective_artist" in review_cols:
            artist_search += " OR COALESCE(r.effective_artist::text, '') ILIKE :q "
        search_sql = f"""
          AND (
            COALESCE(r.title, '') ILIKE :q
            OR COALESCE(r.catalog_number, '') ILIKE :q
            OR COALESCE(r.listing_id, '') ILIKE :q
            {artist_search}
            {seller_search}
          )
        """
        params["q"] = f"%{q.strip()}%"

    if marketplace.strip():
        marketplace_sql = """
          AND lower(btrim(COALESCE(r.marketplace::text, ''))) = lower(btrim(:marketplace))
        """
        params["marketplace"] = marketplace.strip()

    pile_sql = _identity_pile_predicate(identity_pile, review_cols)
    extra_sql = _extra_filter_sql(
        review_cols=review_cols,
        params=params,
        seller=seller,
        media_type=media_type,
        media_group=media_group,
        lot_format=lot_format,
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
    tab_sql = _tab_predicate(tab)
    order_sql = "ORDER BY r.ended_at DESC NULLS LAST, r.listing_id DESC"

    count_sql = text(
        f"""
        SELECT COUNT(*)::bigint
        FROM {relation} AS r
        WHERE EXISTS (
            SELECT 1
            FROM account.auction_listing AS visible
            WHERE visible.account_id = CAST(:account_id AS uuid)
              AND visible.marketplace = r.marketplace
              AND visible.listing_id = r.listing_id
        )
          AND ({tracked_sql})
        {search_sql}
        {marketplace_sql}
        {pile_sql}
        {extra_sql}
        {tab_sql}
        """
    )
    data_sql = text(
        f"""
        SELECT
            {select_sql}
        FROM {relation} AS r
        WHERE EXISTS (
            SELECT 1
            FROM account.auction_listing AS visible
            WHERE visible.account_id = CAST(:account_id AS uuid)
              AND visible.marketplace = r.marketplace
              AND visible.listing_id = r.listing_id
        )
          AND ({tracked_sql})
        {search_sql}
        {marketplace_sql}
        {pile_sql}
        {extra_sql}
        {tab_sql}
        {order_sql}
        LIMIT :limit OFFSET :offset
        """
    )

    with engine.connect() as connection:
        total = int(connection.execute(count_sql, params).scalar_one())
        rows = [
            {key: _jsonable(value) for key, value in dict(row).items()}
            for row in connection.execute(data_sql, params).mappings()
        ]

    rows = _overlay_account_collector(
        engine,
        account_id=account_id,
        rows=rows,
    )

    if progress_filter:
        matched: list[dict[str, Any]] = []
        for row in rows:
            label = _row_lot_progress_label(row)
            row["review_progress"] = label
            if _lot_progress_matches(label, progress_wanted):
                matched.append(row)
        total = len(matched)
        rows = matched[offset : offset + limit]
    elif (media_group or "").strip().lower() in {"lots", "lot"}:
        for row in rows:
            row["review_progress"] = _row_lot_progress_label(row)

    _attach_review_progress(rows)

    for row in rows:
        row["artist"] = _display_artist_for_row(
            title=row.get("title"),
            artist=row.get("artist"),
            tracked_names=tracked_names,
        )
        row["media_type"] = _display_media_for_row(row)
        row["is_lot"] = _row_is_lot(row)
        # Drop lot helper columns from the grid payload; keep account manual_*.
        for key in _LOT_PROGRESS_HELPER_KEYS:
            row.pop(key, None)

    return {"rows": rows, "total": total, "limit": limit, "offset": offset}


_EXPORT_COLUMNS = (
    "marketplace",
    "listing_id",
    "title",
    "artist",
    "media_type",
    "catalog_number",
    "identity_status",
    "seller",
    "ended_at",
    "gross_price_usd",
    "final_price_usd",
    "start_price_usd",
    "bid_count",
    "auction_format",
    "pressing_id",
    "auction_url",
    "is_lot",
)


def export_review_listings_csv(
    engine: Engine,
    *,
    account_id: str,
    **filters: Any,
) -> tuple[str, int, int]:
    """CSV for the current Review filter (capped at 5,000 rows)."""
    payload = load_review_listings(
        engine,
        account_id=account_id,
        limit=5000,
        offset=0,
        export=True,
        **filters,
    )
    rows = list(payload.get("rows") or [])
    total = int(payload.get("total") or len(rows))
    buffer = io.StringIO()
    writer = csv.DictWriter(
        buffer,
        fieldnames=list(_EXPORT_COLUMNS),
        extrasaction="ignore",
        lineterminator="\n",
    )
    writer.writeheader()
    for row in rows:
        writer.writerow({key: row.get(key) for key in _EXPORT_COLUMNS})
    return buffer.getvalue(), len(rows), total


_LP_MEDIA = frozenset({"LP", "LP_BOX_SET", "SINGLE_12_INCH", "12_INCH_SINGLE"})
_CD_MEDIA = frozenset(
    {"CD", "CD_BOX_SET", "CD_SINGLE_8CM", "SHM_CD", "SACD", "BLU_SPEC_CD"}
)
_CASSETTE_MEDIA = frozenset({"CASSETTE", "CASSETTE_BOX_SET"})
_SEVEN_MEDIA = frozenset({"EP_7_INCH"})
_MUSIC_MEDIA = frozenset(
    {
        *_LP_MEDIA,
        *_CD_MEDIA,
        *_CASSETTE_MEDIA,
        *_SEVEN_MEDIA,
        "REEL_TO_REEL",
        "MIXED_MEDIA",
        "VINYL",
    }
)
_LOT_FORMAT_FROM_MEDIA = {
    "LP_BULK_LOT": "LP",
    "CD_BULK_LOT": "CD",
    "EP_BULK_LOT": "EP",
    "CASSETTE_BULK_LOT": "Cassette",
    "MAGAZINE_BULK_LOT": "Magazine",
    "MIXED_BULK_LOT": "Mixed",
}


def _is_lot_media(media: str) -> bool:
    upper = media.upper()
    return "LOT" in upper or "BULK" in upper


def _media_group_membership(media: str) -> set[str]:
    """Which media chips a raw media_type value belongs on."""
    upper = (media or "").strip().upper()
    groups = {"Everything"}
    if _is_lot_media(upper):
        groups.add("Lots")
        return groups
    if upper == "MAGAZINE":
        groups.add("Magazines")
        return groups
    if not upper or upper in _MUSIC_MEDIA:
        groups.add("All music")
    if upper in _LP_MEDIA:
        groups.add("LP")
    if upper in _CD_MEDIA:
        groups.add("CD")
    if upper in _CASSETTE_MEDIA:
        groups.add("Cassette")
    if upper in _SEVEN_MEDIA:
        groups.add('7"')
    return groups


def _identity_bucket(status: str, *, is_lot: bool) -> str:
    if is_lot:
        return "lots"
    normalized = (status or "").strip().lower()
    if normalized in {"matched", "filled_auto", "filled_manual", "confirmed"}:
        return "matched"
    if normalized in {"need_decision", "needs_decision", "review", "ambiguous"}:
        return "need_decision"
    return "unmatched"


def load_review_facets(
    engine: Engine,
    *,
    account_id: str,
    tab: str = "recent",
    q: str = "",
    marketplace: str = "",
    seller: str = "",
    sale_type: str = "",
    verdict: str = "",
    purchase: str = "",
    recent_only: bool = False,
    activity_from: str = "",
    activity_through: str = "",
    media_group: str = "Everything",
) -> dict[str, Any]:
    """One-pass media + identity counts (avoids N COUNT queries that time out)."""
    relation = resolve_review_relation(engine)
    schema_name, relation_name = relation.split(".", 1)
    review_cols = set(relation_columns(engine, schema_name, relation_name))
    tracked_names = enabled_tracked_artist_names(engine, account_id=account_id)
    tracked_sql, tracked_params = tracked_artist_sql_presence_clause(tracked_names)

    params: dict[str, Any] = {"account_id": account_id, **tracked_params}
    search_sql = ""
    marketplace_sql = ""
    if q.strip():
        seller_search = " OR COALESCE(r.seller, '') ILIKE :q " if "seller" in review_cols else ""
        search_sql = f"""
          AND (
            COALESCE(r.title, '') ILIKE :q
            OR COALESCE(r.listing_id, '') ILIKE :q
            OR COALESCE(r.artist, '') ILIKE :q
            OR COALESCE(r.catalog_number, '') ILIKE :q
            {seller_search}
          )
        """
        params["q"] = f"%{q.strip()}%"
    if marketplace.strip():
        marketplace_sql = """
          AND lower(btrim(COALESCE(r.marketplace::text, ''))) = lower(btrim(:marketplace))
        """
        params["marketplace"] = marketplace.strip()

    # Facets ignore media_group / identity_pile so chips show the full breakdown.
    extra_sql = _extra_filter_sql(
        review_cols=review_cols,
        params=params,
        seller=seller,
        media_type="",
        media_group="",
        lot_format="",
        sale_type=sale_type,
        verdict=verdict,
        purchase=purchase,
        recent_only=recent_only,
        activity_from=activity_from,
        activity_through=activity_through,
    )
    tab_sql = _tab_predicate(tab)
    media_select = (
        "upper(btrim(COALESCE(r.media_type::text, '')))"
        if "media_type" in review_cols
        else "''"
    )
    identity_select = (
        "lower(btrim(COALESCE(r.identity_status::text, '')))"
        if "identity_status" in review_cols
        else "''"
    )
    bulk_select = _bulk_lot_sql(review_cols)
    facet_sql = text(
        f"""
        SELECT
            {media_select} AS media,
            {identity_select} AS identity_status,
            ({bulk_select}) AS is_lot,
            COUNT(*)::bigint AS n
        FROM {relation} AS r
        WHERE EXISTS (
            SELECT 1
            FROM account.auction_listing AS visible
            WHERE visible.account_id = CAST(:account_id AS uuid)
              AND visible.marketplace = r.marketplace
              AND visible.listing_id = r.listing_id
        )
          AND ({tracked_sql})
        {search_sql}
        {marketplace_sql}
        {extra_sql}
        {tab_sql}
        GROUP BY 1, 2, 3
        """
    )

    media_counts = {
        "All music": 0,
        "LP": 0,
        "CD": 0,
        "Cassette": 0,
        '7"': 0,
        "Lots": 0,
        "Magazines": 0,
        "Everything": 0,
    }
    identity_counts = {
        "all": 0,
        "matched": 0,
        "need_decision": 0,
        "unmatched": 0,
        "lots": 0,
    }
    lot_format_counts = {
        "All": 0,
        "LP": 0,
        "Cassette": 0,
        "CD": 0,
        "EP": 0,
        "Magazine": 0,
        "Mixed": 0,
    }
    lot_quality_counts = {
        "Music formats": 0,
        "Magazines": 0,
        "Print / photo": 0,
        "Blank media": 0,
        "Other / odd": 0,
    }
    active_group = (media_group or "Everything").strip() or "Everything"
    _PAPER = {"PRINT", "PHOTO", "PHOTOBOOK", "STAMP", "SHEET_MUSIC"}
    _MUSIC_LOT = _LP_MEDIA | _CD_MEDIA | _CASSETTE_MEDIA | _SEVEN_MEDIA | {
        "VINYL",
        "EP",
        "MIXED_MEDIA",
        "LP_BULK_LOT",
        "CD_BULK_LOT",
        "EP_BULK_LOT",
        "CASSETTE_BULK_LOT",
        "MIXED_BULK_LOT",
        "BULK_LOT",
    }

    with engine.connect() as connection:
        rows = connection.execute(facet_sql, params).mappings().all()

    for row in rows:
        media = str(row.get("media") or "")
        status = str(row.get("identity_status") or "")
        count = int(row.get("n") or 0)
        is_lot = bool(row.get("is_lot")) or _is_lot_media(media)
        membership = (
            {"Everything", "Lots"}
            if is_lot
            else _media_group_membership(media)
        )
        for group in membership:
            media_counts[group] = media_counts.get(group, 0) + count
        in_active_view = active_group in membership or active_group == "Everything"
        if in_active_view:
            bucket = _identity_bucket(status, is_lot=is_lot)
            identity_counts[bucket] = identity_counts.get(bucket, 0) + count
            identity_counts["all"] = identity_counts.get("all", 0) + count
        elif active_group == "All music" and is_lot:
            # Streamlit still parks lot counts beside All music.
            identity_counts["lots"] = identity_counts.get("lots", 0) + count
        if is_lot:
            lot_format_counts["All"] += count
            kind = _LOT_FORMAT_FROM_MEDIA.get(media.upper())
            if kind:
                lot_format_counts[kind] = lot_format_counts.get(kind, 0) + count
            else:
                upper = media.upper()
                if upper in _LP_MEDIA:
                    lot_format_counts["LP"] += count
                elif upper in _CD_MEDIA:
                    lot_format_counts["CD"] += count
                elif upper in _CASSETTE_MEDIA:
                    lot_format_counts["Cassette"] += count
                elif upper in _SEVEN_MEDIA or upper == "EP":
                    lot_format_counts["EP"] += count
                elif upper == "MAGAZINE":
                    lot_format_counts["Magazine"] += count
                else:
                    lot_format_counts["Mixed"] += count
            upper = media.upper()
            if not upper:
                lot_quality_counts["Blank media"] += count
            elif upper == "MAGAZINE" or upper == "MAGAZINE_BULK_LOT":
                lot_quality_counts["Magazines"] += count
            elif upper in _PAPER:
                lot_quality_counts["Print / photo"] += count
            elif upper in _MUSIC_LOT:
                lot_quality_counts["Music formats"] += count
            else:
                lot_quality_counts["Other / odd"] += count

    lot_progress_counts: dict[str, int] = {}
    if active_group.lower() in {"lots", "lot"}:
        progress_names = ["marketplace", "listing_id", *_LOT_PROGRESS_COLUMNS]
        seen: set[str] = set()
        progress_parts: list[str] = []
        for name in progress_names:
            if name not in review_cols or name in seen:
                continue
            seen.add(name)
            progress_parts.append(f"r.{_quote_ident(name)}")
        if not progress_parts:
            progress_parts = ["r.marketplace", "r.listing_id", "r.title"]
        # Lots view only — reuse media_group=Lots filter for progress piles.
        lot_params = dict(params)
        lot_extra = _extra_filter_sql(
            review_cols=review_cols,
            params=lot_params,
            seller=seller,
            media_type="",
            media_group="Lots",
            lot_format="",
            sale_type=sale_type,
            verdict=verdict,
            purchase=purchase,
            recent_only=recent_only,
            activity_from=activity_from,
            activity_through=activity_through,
        )
        progress_sql = text(
            f"""
            SELECT
                {", ".join(progress_parts)}
            FROM {relation} AS r
            WHERE EXISTS (
                SELECT 1
                FROM account.auction_listing AS visible
                WHERE visible.account_id = CAST(:account_id AS uuid)
                  AND visible.marketplace = r.marketplace
                  AND visible.listing_id = r.listing_id
            )
              AND ({tracked_sql})
            {search_sql}
            {marketplace_sql}
            {lot_extra}
            {tab_sql}
            LIMIT 5000
            """
        )
        with engine.connect() as connection:
            progress_rows = [
                {key: _jsonable(value) for key, value in dict(row).items()}
                for row in connection.execute(progress_sql, lot_params).mappings()
            ]
        not_done = 0
        processed = 0
        for row in progress_rows:
            label = _row_lot_progress_label(row)
            if label == "Not done":
                not_done += 1
            else:
                processed += 1
        lot_progress_counts = {
            "all": len(progress_rows),
            "not_done": not_done,
            "processed": processed,
        }

    return {
        "media_groups": media_counts,
        "identity_piles": identity_counts,
        "lot_formats": lot_format_counts if active_group.lower() in {"lots", "lot"} else {},
        "lot_quality": lot_quality_counts if active_group.lower() in {"lots", "lot"} else {},
        "lot_progress": lot_progress_counts,
    }


def load_review_listing(
    engine: Engine,
    *,
    account_id: str,
    marketplace: str,
    listing_id: str,
) -> dict[str, Any] | None:
    """One listing detail row, or None if not visible."""
    result = load_review_listings(
        engine,
        account_id=account_id,
        limit=1,
        offset=0,
        tab="recent",
        q=listing_id,
    )
    for row in result["rows"]:
        if (
            str(row.get("marketplace") or "").casefold() == marketplace.casefold()
            and str(row.get("listing_id") or "") == listing_id
        ):
            return row
    # Exact fetch without search noise
    relation = resolve_review_relation(engine)
    with engine.connect() as connection:
        row = connection.execute(
            text(
                f"""
                SELECT r.*
                FROM {relation} AS r
                WHERE lower(btrim(r.marketplace)) = lower(btrim(:marketplace))
                  AND r.listing_id = :listing_id
                  AND EXISTS (
                    SELECT 1 FROM account.auction_listing v
                    WHERE v.account_id = CAST(:account_id AS uuid)
                      AND v.marketplace = r.marketplace
                      AND v.listing_id = r.listing_id
                  )
                LIMIT 1
                """
            ),
            {
                "account_id": account_id,
                "marketplace": marketplace,
                "listing_id": listing_id,
            },
        ).mappings().first()
    if row is None:
        return None
    payload = {key: _jsonable(value) for key, value in dict(row).items()}
    payload = _overlay_account_collector(
        engine,
        account_id=account_id,
        rows=[payload],
    )[0]
    tracked_names = enabled_tracked_artist_names(engine, account_id=account_id) or ()
    artist_raw = payload.get("effective_artist") or payload.get("artist")
    payload["artist"] = _display_artist_for_row(
        title=payload.get("title"),
        artist=artist_raw,
        tracked_names=tuple(tracked_names),
    )
    _attach_review_progress([payload])
    return payload


def save_collector_overrides(
    engine: Engine,
    *,
    account_id: str,
    user_id: str,
    marketplace: str,
    listing_id: str,
    values: dict[str, Any],
) -> dict[str, Any]:
    """Upsert collector override columns for one visible listing."""
    columns = set(relation_columns(engine, "warehouse", "auction_collector"))
    if "account_id" not in columns:
        raise RuntimeError(
            "Phase D account scoping is not installed for warehouse.auction_collector."
        )

    normalized: dict[str, Any] = {}
    for key, value in values.items():
        name = key[10:] if key.startswith("collector_") else key
        normalized[name] = value

    write_aliases = {
        "in_collection": "manual_purchased",
        "purchase_date": "manual_purchase_date",
        "purchase_price": "manual_purchase_price",
        "purchase_currency": "manual_purchase_currency",
    }
    for source_name, dest_name in write_aliases.items():
        if source_name in normalized and dest_name in columns:
            normalized.setdefault(dest_name, normalized[source_name])

    allowed = {
        column: value
        for column, value in normalized.items()
        if column in columns
        and column not in {"account_id", "marketplace", "listing_id"}
    }

    with account_transaction(
        engine,
        account_id=account_id,
        user_id=user_id,
    ) as connection:
        visible = connection.execute(
            text(
                """
                SELECT 1
                FROM account.auction_listing
                WHERE account_id = CAST(:account_id AS uuid)
                  AND lower(btrim(marketplace)) = lower(btrim(:marketplace))
                  AND listing_id = :listing_id
                """
            ),
            {
                "account_id": account_id,
                "marketplace": marketplace,
                "listing_id": listing_id,
            },
        ).scalar_one_or_none()
        if visible is None:
            raise PermissionError(
                "The selected listing is not visible to this account."
            )

        connection.execute(
            text(
                """
                INSERT INTO warehouse.auction_collector (
                    account_id, marketplace, listing_id
                )
                VALUES (
                    CAST(:account_id AS uuid),
                    CAST(:marketplace AS character varying),
                    CAST(:listing_id AS character varying)
                )
                ON CONFLICT (account_id, marketplace, listing_id)
                WHERE account_id IS NOT NULL
                DO NOTHING
                """
            ),
            {
                "account_id": account_id,
                "marketplace": marketplace,
                "listing_id": listing_id,
            },
        )

        if allowed or "updated_at" in columns:
            assignments = [
                f"{_quote_ident(column)} = :{column}" for column in allowed
            ]
            if "updated_at" in columns:
                assignments.append("updated_at = now()")
            if assignments:
                connection.execute(
                    text(
                        f"""
                        UPDATE warehouse.auction_collector
                        SET {", ".join(assignments)}
                        WHERE account_id = CAST(:account_id AS uuid)
                          AND marketplace = CAST(:marketplace AS character varying)
                          AND listing_id = CAST(:listing_id AS character varying)
                        """
                    ),
                    {
                        "account_id": account_id,
                        "marketplace": marketplace,
                        "listing_id": listing_id,
                        **allowed,
                    },
                )

    detail = load_review_listing(
        engine,
        account_id=account_id,
        marketplace=marketplace,
        listing_id=listing_id,
    )
    return detail or {"marketplace": marketplace, "listing_id": listing_id, **allowed}
