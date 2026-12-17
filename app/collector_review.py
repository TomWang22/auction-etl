"""Database-driven Auction Collector Review."""

from __future__ import annotations

import json
import os
import re
import sys
import threading
import time
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any, Iterable

EBAY_US_TAX_RATE = Decimal("0.0625")

ROOT = Path(__file__).resolve().parents[1]

if str(ROOT) not in sys.path:
    sys.path.insert(
        0,
        str(ROOT),
    )

import altair as alt
import pandas as pd
import streamlit as st
from st_aggrid import AgGrid, JsCode
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

from auction_etl.auth.context import AccountContext
from auction_etl.auth.streamlit_auth import (
    render_account_menu,
    require_authenticated_account,
)
from auction_etl.services.account_scope import account_transaction
from auction_etl.runtime_authority import cloud_runtime_detected
from auction_etl.services.fx import latest_rate
from auction_etl.streamlit_reload import reload_modules_if_changed
import auction_etl.services.tracked_listing_scope as _tracked_scope
import auction_etl.classifiers.media as _media_classifier
import app.collector_review_support as _collector_support
import auction_etl.services.discogs_identity as _discogs_identity
import auction_etl.services.discogs_cover as _discogs_cover
import auction_etl.reporting.main_review_integration as _main_review_integration
import auction_etl.services.discogs_fill as _discogs_fill

import app.navigation as _app_navigation

reload_modules_if_changed(
    (
        _tracked_scope,
        _media_classifier,
        _collector_support,
        _discogs_identity,
        _discogs_cover,
        _main_review_integration,
        _discogs_fill,
        _app_navigation,
    ),
    cache_key="_auction_etl_review_reload",
)

from auction_etl.services.tracked_listing_scope import (
    enabled_tracked_artist_names,
    filter_rows_to_tracked_artists,
    tracked_artist_sql_presence_clause,
    listing_belongs_to_tracked_artists,
)

from app.collector_analytics_editor import (
    render_collector_analytics_editor,
)

from app.collector_export import render_export_toolbar

from app.collector_review_support import (
    _catalog_helpers,
    _media_helpers,
    apply_local_identity,
    apply_pressing_copy_facts,
    as_boolean,
    auction_timeline_caption,
    automatic_catalog,
    coerce_review_patch_value,
    date_pressing_type,
    patch_release_year,
    review_media_from_discogs,
    automatic_disc_count,
    automatic_media_type,
    automatic_lot_condition,
    automatic_lot_verdict,
    counted_reference_lot,
    automatic_pressing_group,
    automatic_pressing_type,
    automatic_region,
    automatic_sale_type,
    clean_text,
    derive_pressing_group_key,
    derive_pressing_token,
    derive_sale_type,
    display_listing_catalog,
    display_matrix_catalog,
    drop_overlapping_buyee_for_yahoo_rows,
    drop_overlapping_yahoo_fleamarket_for_auction_rows,
    drop_overlapping_gripsweat_rows,
    form_choice,
    form_disc_count,
    form_flag,
    form_text,
    _is_cassette,
    condition_grade_options,
    grades_when_sealed,
    SEALED_GRADE,
    stated_completeness,
    parse_seller_report,
    condition_profile,
    PAPER_MEDIA,
    obi_for_region,
    obi_label_for_region,
    obi_value_for_region,
    factory_pack_sentence,
    edition_values_from_form,
    factory_no_insert_implies_no_poster,
    notes_insert_fact,
    notes_with_insert_fact,
    notes_with_lot_mix,
    notes_without_insert_fact,
    notes_without_lot_mix,
    notes_without_pack_facts,
    lot_mix_from_notes,
    lot_mix_from_title,
    FACTORY_NO_INSERT_NOTE,
    FACTORY_NO_OBI,
    FACTORY_NO_POSTER,
    INSERT_ONLY_NOTE,
    LP_INSERT_OPTIONS,
    LP_OBI_OPTIONS,
    LP_POSTER_OPTIONS,
    MISSING_INSERT,
    MISSING_INSERT_ONLY,
    MISSING_INSERT_ONLY_NOTE,
    MISSING_OBI,
    MISSING_POSTER,
    MISSING_POSTER_ONLY,
    MISSING_POSTER_ONLY_NOTE,
    PINUP_INSERT_NOTE,
    obi_choice_value,
    poster_choice_value,
    poster_owns_insert,
    format_count,
    identity_matches_queue,
    identity_mix_caption,
    place_review_media,
    listing_counts_as_lot,
    review_lot_flag,
    rows_kept_after_search,
    review_media_slot,
    is_missing,
    save_choice,
    save_count,
    save_flag,
    save_text,
    grid_row_identity,
    _grid_click_identity,
    listing_identity,
    listing_stays_open,
    neighbor_listing_identity,
    next_open_listing,
    unchecked_review_identities,
    listing_option_label,
    auction_outcome_chart,
    format_chart_bucket,
    lot_sale_points,
    chart_point_identity,
    marketplace_source_label,
    collector_save_subject,
    log_review_save_timing,
    no_bid_auction_rows,
    omit_no_bid_auctions,
    pressing_menu_year,
    pressing_type_label,
    sales_without_no_bid_auctions,
    recent_change_facts,
    mass_saved_stamps,
    review_progress,
    PROGRESS_ADJUSTED,
    PROGRESS_NOT_DONE,
    PROGRESS_PROCESSED,
    PROGRESS_TOUCHED,
    LOT_PROGRESS_ALL,
    seller_condition_summary,
    media_matches_group,
    media_matches_scene,
    safe_float,
    safe_int,
    shortlist_preview_label,
    shortlist_preview_thumb,
    IDENTITY_QUEUE_ALL,
    MEDIA_GROUP_ALL_MUSIC,
    MEDIA_GROUP_EVERYTHING,
    MEDIA_GROUP_LP,
    MEDIA_GROUP_LOTS,
    LOT_FORMAT_ALL,
    LOT_FORMAT_OPTIONS,
    BULK_LOT_MEDIA,
    bulk_lot_media,
    lot_count_noun,
    MEDIA_GROUP_OPTIONS,
    MEDIA_GROUP_TWELVE,
    MEDIA_GROUPS_SKIP_SCENE,
    SCENE_ALL,
    SCENE_OPTIONS,
    SOURCE_ORDER,
    TWELVE_INCH_MEDIA,
)
from auction_etl.reporting.main_review_integration import (
    integrate_recent_activity,
    load_gripsweat_records,
)
from auction_etl.services.sold_item_overlap import (
    apply_gripsweat_official_usd,
    gripsweat_listing_id_from_row,
)
from auction_etl.services.discogs_identity import (
    discogs_format_label,
    listing_format_label,
    jukebox_promo_catalog,
    known_album_phrase,
    listing_identity_catalog,
    listing_media_compatible,
    listing_search_artist,
    query_is_year,
    search_user_catalog,
    shortlist_agrees_with_listing,
    visible_shortlist_hits,
)
from auction_etl.services.discogs_client import (
    DiscogsClient,
    DiscogsRateLimitError,
)
from auction_etl.services.discogs_cover import (
    rank_catalog_covers,
)
from auction_etl.services.discogs_fill import (
    apply_release_choice,
    research_listing_identity,
)
from auction_etl.services.discogs_identity import map_release_payload
render_navigation = _app_navigation.render_navigation


def title_classification(
    title: Any,
) -> tuple[str | None, str | None, bool]:
    """Media, catalog, and bulk hints taken from the listing title."""
    text = clean_text(title)
    if not text:
        return None, None, False

    catalog_token, _fold, _junk = _catalog_helpers()
    classify_media_details, _is_job_lot = _media_helpers()
    details = classify_media_details(text)
    return (
        details.format,
        catalog_token(title=text),
        details.bulk_lot,
    )


DATABASE_URL = os.environ.get(
    "DATABASE_URL",
    "postgresql://auction:auction@localhost:5544/auction_warehouse",
)

PAGE_SIZE_OPTIONS = (
    50,
    100,
    250,
)

SELECTED_LISTING_KEY = "_selected_listing_identity"
JUMP_LISTING_KEY = "collector_jump_listing"
PENDING_JUMP_LISTING_KEY = "_pending_jump_listing_identity"
RESET_JUMP_LISTING_KEY = "_reset_jump_listing"
TABLE_SELECTION_REVISION_KEY = "_listing_table_selection_revision"
LIVE_REVIEW_RENDERED_AT_KEY = "_collector_live_review_rendered_at"
REVIEW_SAVE_PATCHES_KEY = "_review_save_patches"
DISCOGS_FILL_KEY_PREFIX = "_discogs_fill:"

MEDIA_OPTIONS = (
    "Automatic / unset",
    "LP_BULK_LOT",
    "CD_BULK_LOT",
    "EP_BULK_LOT",
    "CASSETTE_BULK_LOT",
    "MIXED_BULK_LOT",
    "MAGAZINE_BULK_LOT",
    "BULK_LOT",
    "LP",
    "EP_7_INCH",
    "SINGLE_12_INCH",
    "CD",
    "CD_BOX_SET",
    "CASSETTE",
    "DVD",
    "VHS",
    "MAGAZINE",
    "PHOTO",
    "PHOTOBOOK",
    "OTHER",
)

MEDIA_OPTION_LABELS = {
    "Automatic / unset": "Automatic / unset",
    **BULK_LOT_MEDIA,
    "BULK_LOT": "Bulk lot",
    "LP": "LP",
    "EP_7_INCH": 'EP / 7"',
    "SINGLE_12_INCH": '12"',
    "CD": "CD",
    "CD_BOX_SET": "CD box set",
    "CASSETTE": "Cassette",
    "DVD": "DVD",
    "VHS": "VHS",
    "MAGAZINE": "Magazine",
    "PHOTO": "Photo",
    "PHOTOBOOK": "Photobook",
    "OTHER": "Other",
}

REGION_OPTIONS = (
    "Automatic / unset",
    "Japan",
    "Hong Kong",
    "Taiwan",
    "Singapore",
    "Malaysia",
    "South Korea",
    "China",
    "United States",
    "United Kingdom",
    "Europe",
    "Other",
)

PRESSING_TYPE_OPTIONS = (
    "Automatic / unset",
    "STANDARD",
    "FIRST_PRESSING",
    "PROMO_SAMPLE",
    "REISSUE",
)

SALE_TYPE_OPTIONS = (
    "Automatic / unset",
    "AUCTION",
    "FIXED_PRICE",
    "FIXED_PRICE_OBO",
    "UNKNOWN",
)

VERDICT_OPTIONS = (
    "Automatic / unset",
    "PASS",
    "WATCH",
    "REFERENCE_ONLY",
    "REJECT",
)

# CDs are a jewel case, a booklet, and a disc. The seller's scale is not the vinyl one.
CD_MEDIA = {
    "CD",
    "CD_BOX_SET",
    "SHM_CD",
    "SACD",
    "BLU_SPEC_CD",
    "CD_SINGLE_8CM",
}
TRI_STATE_OPTIONS = (
    "Automatic / unset",
    "Yes",
    "No",
)


st.set_page_config(
    page_title="Review marketplace sales",
    page_icon="🔎",
    layout="wide",
)

if cloud_runtime_detected():
    st.error(
        "Auction ETL keeps its database on this machine. "
        "The hosted database-backed UI is disabled."
    )
    st.caption(
        "Run Collector Review locally against "
        "127.0.0.1:5544/auction_warehouse."
    )
    st.stop()

render_navigation(current_page="collector_review.py")

st.markdown(
    """
    <style>
    div[data-testid="stMetric"] {
        border: 1px solid rgba(49, 51, 63, 0.14);
        border-radius: 0.65rem;
        padding: 0.65rem 0.85rem;
    }

    div[data-testid="stDataFrame"] {
        border: 1px solid rgba(49, 51, 63, 0.12);
        border-radius: 0.65rem;
        overflow: hidden;
    }

    .collector-subtle {
        color: rgba(49, 51, 63, 0.62);
        font-size: 0.92rem;
    }

    [class*="st-key-identity-pile-"] button {
        min-height: 7.25rem;
        justify-content: flex-start;
        align-items: flex-start;
        text-align: left;
        border-left-width: 6px !important;
        border-left-style: solid !important;
        white-space: pre-wrap;
    }

    [class*="st-key-identity-pile-"] button [data-testid="stMarkdownContainer"] p {
        margin: 0;
        text-align: left;
        white-space: pre-wrap;
        line-height: 1.35;
    }

    [class*="st-key-identity-pile-"] button p strong {
        display: block;
        margin-bottom: 0.35rem;
        font-size: 1.55rem;
        line-height: 1.15;
        font-weight: 700;
    }

    [class*="st-key-identity-pile-all"] button {
        border-left-color: #64748b !important;
        background: color-mix(in srgb, #64748b 12%, transparent);
    }

    [class*="st-key-identity-pile-matched"] button {
        border-left-color: #15803d !important;
        background: color-mix(in srgb, #15803d 16%, transparent);
    }

    [class*="st-key-identity-pile-review"] button {
        border-left-color: #c2410c !important;
        background: color-mix(in srgb, #c2410c 16%, transparent);
    }

    [class*="st-key-identity-pile-unmatched"] button {
        border-left-color: #64748b !important;
        background: color-mix(in srgb, #475569 16%, transparent);
    }

    [class*="st-key-identity-pile-lots"] button {
        border-left-color: #7c3aed !important;
        background: color-mix(in srgb, #7c3aed 16%, transparent);
    }

    [class*="st-key-identity-pile-"][class*="-on"] button {
        box-shadow: inset 0 0 0 1px currentColor;
        font-weight: 600;
    }
    </style>
    """,
    unsafe_allow_html=True,
)


def sqlalchemy_database_url(url: str) -> str:
    """Use SQLAlchemy's Psycopg 3 dialect."""
    if url.startswith(
        "postgresql+psycopg://"
    ):
        return url

    if url.startswith(
        "postgresql://"
    ):
        return url.replace(
            "postgresql://",
            "postgresql+psycopg://",
            1,
        )

    return url


@st.cache_resource
def get_engine() -> Engine:
    """Create the shared SQLAlchemy engine."""
    return create_engine(
        sqlalchemy_database_url(
            DATABASE_URL
        ),
        pool_pre_ping=True,
    )


def account_refresh_is_active(
    account_id: str,
) -> bool:
    """Return whether this account has a queued or running refresh."""
    statement = text(
        """
        SELECT EXISTS (
            SELECT 1
            FROM ops.refresh_job
            WHERE account_id = CAST(
                :account_id AS uuid
            )
              AND state IN (
                  'queued',
                  'running'
              )
        )
        """
    )

    try:
        with get_engine().connect() as connection:
            return bool(
                connection.execute(
                    statement,
                    {
                        "account_id":
                            account_id,
                    },
                ).scalar_one()
            )
    except Exception:
        return False


@st.fragment(
    run_every="3s",
)
def rerun_review_while_refresh_active(
    account_id: str,
) -> None:
    """Refresh the full review page while durable ingestion is active."""
    if not account_refresh_is_active(
        account_id
    ):
        return

    rendered_at = float(
        st.session_state.get(
            LIVE_REVIEW_RENDERED_AT_KEY,
            0.0,
        )
        or 0.0
    )

    if (
        time.monotonic()
        - rendered_at
        < 2.5
    ):
        return

    invalidate_review_records()
    st.rerun()


ACCOUNT_CONTEXT = require_authenticated_account(
    get_engine()
)
render_account_menu(
    ACCOUNT_CONTEXT
)


def quote_identifier(
    identifier: str,
) -> str:
    """Quote a trusted SQL identifier."""
    if not re.fullmatch(
        r"[A-Za-z_][A-Za-z0-9_]*",
        identifier,
    ):
        raise ValueError(
            f"Unsafe SQL identifier: {identifier!r}"
        )

    return f'"{identifier}"'


@st.cache_data(
    ttl=180,
    show_spinner=False,
)
def relation_columns(
    schema_name: str,
    relation_name: str,
) -> tuple[str, ...]:
    """Return database relation columns."""
    statement = text(
        """
        SELECT column_name
        FROM information_schema.columns
        WHERE table_schema = :schema_name
          AND table_name = :relation_name
        ORDER BY ordinal_position
        """
    )

    with get_engine().connect() as connection:
        rows = connection.execute(
            statement,
            {
                "schema_name": schema_name,
                "relation_name": relation_name,
            },
        ).scalars()

        return tuple(rows)


@st.cache_data(
    ttl=180,
    show_spinner=False,
)
def review_relation() -> str:
    """Resolve the best available collector view."""
    statement = text(
        """
        SELECT
            to_regclass(
                'warehouse.auction_collector_review'
            ),
            to_regclass(
                'warehouse.auction_collector_effective'
            )
        """
    )

    with get_engine().connect() as connection:
        review_view, effective_view = (
            connection.execute(
                statement
            ).one()
        )

    if review_view:
        return (
            "warehouse."
            "auction_collector_review"
        )

    if effective_view:
        return (
            "warehouse."
            "auction_collector_effective"
        )

    return "warehouse.auction"


def coalesce_series(
    dataframe: pd.DataFrame,
    candidates: Iterable[str],
) -> pd.Series:
    """Coalesce the first populated candidate columns."""
    result = pd.Series(
        pd.NA,
        index=dataframe.index,
        dtype="object",
    )

    for candidate in candidates:
        if candidate in dataframe.columns:
            result = result.combine_first(
                dataframe[candidate]
            )

    return result


def collector_value(
    row: pd.Series,
    column_name: str,
) -> Any:
    """Read a collector value from joined aliases."""
    aliases = {
        "in_collection": "manual_purchased",
        "purchase_date": "manual_purchase_date",
        "purchase_price": "manual_purchase_price",
        "purchase_currency": "manual_purchase_currency",
    }
    names = [column_name]
    mapped = aliases.get(column_name)
    if mapped:
        names.append(mapped)
    for name in names:
        for candidate in (
            f"collector_{name}",
            name,
        ):
            if candidate in row.index:
                value = row[candidate]

                if not is_missing(value):
                    return value

    return None


@st.cache_data(
    ttl=180,
    show_spinner=False,
)
def load_records(account_id: str) -> pd.DataFrame:
    """Load only listings visible to the authenticated account."""
    relation = review_relation()

    collector_columns = relation_columns(
        "warehouse",
        "auction_collector",
    )

    if "account_id" not in collector_columns:
        raise RuntimeError(
            "Phase D account scoping is not installed for "
            "warehouse.auction_collector."
        )

    joined_columns = []
    # Review view already carries seller stats / duration metrics / many
    # auto fields. Cold-load only the account-scoped edit columns.
    skip_collector_join = {
        "id",
        "account_id",
        "marketplace",
        "listing_id",
        # Bulk-refresh hash. About half a megabyte, never shown.
        "source_fingerprint",
        "seller_total_sales",
        "seller_first_sale_at",
        "seller_last_sale_at",
        "seller_average_gross_price",
        "repeat_seller",
        "auction_duration_days",
        "start_to_finish_multiplier",
        "bids_per_day",
    }

    for column_name in collector_columns:
        if column_name in skip_collector_join:
            continue
        if column_name.startswith("auto_"):
            continue

        joined_columns.append(
            (
                f"c.{quote_identifier(column_name)} "
                f"AS {quote_identifier('collector_' + column_name)}"
            )
        )

    joined_sql = ""

    if joined_columns:
        joined_sql = ",\n" + ",\n".join(
            joined_columns
        )

    tracked_names = enabled_tracked_artist_names(
        get_engine(),
        account_id=account_id,
    )
    tracked_sql, tracked_params = tracked_artist_sql_presence_clause(
        tracked_names,
    )

    query = text(
        f"""
        SELECT
            r.*
            {joined_sql}
        FROM {relation} AS r
        LEFT JOIN warehouse.auction_collector AS c
          ON c.account_id = CAST(:account_id AS uuid)
         AND c.marketplace = r.marketplace
         AND c.listing_id = r.listing_id
        WHERE EXISTS (
            SELECT 1
            FROM account.auction_listing AS visible
            WHERE visible.account_id = CAST(:account_id AS uuid)
              AND visible.marketplace = r.marketplace
              AND visible.listing_id = r.listing_id
        )
          AND {tracked_sql}
        """
    )

    parameters = {
        "account_id": account_id,
        **tracked_params,
    }

    load_timing = os.environ.get(
        "AUCTION_REVIEW_LOAD_TIMING",
        "",
    ).strip() in {"1", "true", "yes"}
    phase_started = time.monotonic()

    def _mark_load_phase(name: str) -> None:
        nonlocal phase_started
        if not load_timing:
            return
        elapsed_ms = int((time.monotonic() - phase_started) * 1000)
        print(
            f"REVIEW_LOAD_TIMING phase={name} ms={elapsed_ms} account={account_id}",
            flush=True,
        )
        phase_started = time.monotonic()

    with get_engine().connect() as connection:
        native_records = pd.read_sql_query(
            query,
            connection,
            params=parameters,
        )
        gripsweat_usd_rows = pd.read_sql_query(
            """
            SELECT
                original_listing_id,
                gripsweat_url,
                gripsweat_item_id,
                sold_price,
                currency,
                sold_at
            FROM warehouse.gripsweat_sale
            """,
            connection,
        )
    _mark_load_phase("sql_review_join")

    # Warehouse already stores Gripsweat-only sales. Concatenating the
    # archive again invented a second ID for the same eBay sale.
    combined = drop_overlapping_gripsweat_rows(native_records)
    # Buyee listing_id is the Yahoo auction id; Yahoo Auctions is canonical.
    combined = drop_overlapping_buyee_for_yahoo_rows(combined)
    combined = drop_overlapping_yahoo_fleamarket_for_auction_rows(combined)

    official_usd_index = {}
    for row in gripsweat_usd_rows.to_dict(orient="records"):
        listing_id = gripsweat_listing_id_from_row(row)
        if listing_id:
            official_usd_index[listing_id] = row

    combined = apply_gripsweat_official_usd(
        combined,
        official_usd_index,
    )
    _mark_load_phase("dedupe_usd")

    # SQL already coarse-filtered; Python refine removes family-name false hits.
    if tracked_names and not combined.empty:
        title_series = coalesce_series(combined, ("title",))
        artist_series = coalesce_series(
            combined,
            ("effective_artist", "artist"),
        )
        keep = filter_rows_to_tracked_artists(
            title_series.tolist(),
            artist_series.tolist(),
            tracked_names=tracked_names,
        )
        combined = combined.loc[keep].reset_index(drop=True)
    _mark_load_phase("tracked_filter")

    # Seller reports only for rows that survived the tracked filter.
    if not combined.empty and {"marketplace", "listing_id"} <= set(
        combined.columns
    ):
        marketplaces = sorted(
            {
                str(value).strip()
                for value in combined["marketplace"].tolist()
                if value is not None and str(value).strip()
            }
        )
        listing_ids = sorted(
            {
                str(value).strip()
                for value in combined["listing_id"].tolist()
                if value is not None and str(value).strip()
            }
        )
        if marketplaces and listing_ids:
            seller_reports = pd.read_sql(
                text(
                    """
                    SELECT
                        marketplace,
                        listing_id,
                        description AS seller_report_text,
                        updated_at AS seller_report_updated_at
                    FROM warehouse.auction_detail
                    WHERE description IS NOT NULL
                      AND btrim(description) <> ''
                      AND marketplace = ANY(:marketplaces)
                      AND listing_id = ANY(:listing_ids)
                    """
                ),
                get_engine(),
                params={
                    "marketplaces": marketplaces,
                    "listing_ids": listing_ids,
                },
            )
            if not seller_reports.empty:
                combined = combined.merge(
                    seller_reports,
                    on=["marketplace", "listing_id"],
                    how="left",
                )
    _mark_load_phase("seller_reports")
    records = prepare_records(
        apply_pressing_copy_facts(
            combined,
            pd.read_sql(
                text(
                    """
                    SELECT
                        pressing.id,
                        pressing.discogs_master_id,
                        pressing.release_year,
                        family.original_release_year,
                        pressing.generation,
                        pressing.media_type,
                        pressing.format_detail,
                        pressing.notes
                    FROM warehouse.pressing_identity AS pressing
                    LEFT JOIN warehouse.release_family AS family
                      ON family.id = pressing.release_family_id
                    """
                ),
                get_engine(),
            ),
        )
    )
    _mark_load_phase("prepare_pressing")
    # Media chips + progress after the tracked filter. Cached for 180s so
    # chip clicks do not redo this work on every Streamlit rerun.
    records = complete_review_records(records)
    records = apply_local_identity(records)
    records = integrate_recent_activity(records)
    _mark_load_phase("complete_identity_activity")
    return records



def prepare_records(
    dataframe: pd.DataFrame,
) -> pd.DataFrame:
    """Create consistent display and filter columns."""
    frame = dataframe.copy()

    frame["marketplace"] = coalesce_series(
        frame,
        ("marketplace",),
    ).map(clean_text)
    frame["source_display"] = frame["marketplace"].map(
        marketplace_source_label
    )

    frame["listing_id"] = coalesce_series(
        frame,
        ("listing_id",),
    ).map(clean_text)

    frame["title"] = coalesce_series(
        frame,
        ("title",),
    ).map(clean_text)

    frame["seller"] = coalesce_series(
        frame,
        ("seller", "seller_name"),
    ).map(clean_text)

    frame["artist_display"] = coalesce_series(
        frame,
        (
            "effective_artist",
            "artist",
        ),
    ).map(clean_text)

    frame["auction_url"] = coalesce_series(
        frame,
        ("auction_url",),
    ).map(clean_text)

    frame["currency_display"] = coalesce_series(
        frame,
        ("currency",),
    ).map(clean_text)

    frame["opening_display"] = pd.to_datetime(
        coalesce_series(
            frame,
            (
                "opening_at",
                "started_at",
                "_source_first_seen_at",
            ),
        ),
        errors="coerce",
        utc=True,
    )

    frame["closing_display"] = pd.to_datetime(
        coalesce_series(
            frame,
            (
                "closing_at",
                "ended_at",
            ),
        ),
        errors="coerce",
        utc=True,
    )

    frame["starting_local"] = pd.to_numeric(
        coalesce_series(
            frame,
            (
                "start_price",
                "starting_price",
            ),
        ),
        errors="coerce",
    )

    frame["hammer_local"] = pd.to_numeric(
        coalesce_series(
            frame,
            ("final_price",),
        ),
        errors="coerce",
    )

    frame["tax_local"] = pd.to_numeric(
        coalesce_series(
            frame,
            ("tax_amount",),
        ),
        errors="coerce",
    )

    frame["total_local"] = pd.to_numeric(
        coalesce_series(
            frame,
            (
                "gross_price",
                "current_price_gross",
            ),
        ),
        errors="coerce",
    )

    frame["buyout_local"] = pd.to_numeric(
        coalesce_series(
            frame,
            ("buyout_price_gross",),
        ),
        errors="coerce",
    )

    frame["starting_usd"] = pd.to_numeric(
        coalesce_series(
            frame,
            ("start_price_usd",),
        ),
        errors="coerce",
    )

    frame["hammer_usd"] = pd.to_numeric(
        coalesce_series(
            frame,
            ("final_price_usd",),
        ),
        errors="coerce",
    )

    frame["tax_usd_display"] = pd.to_numeric(
        coalesce_series(
            frame,
            ("tax_usd",),
        ),
        errors="coerce",
    )

    frame["total_usd"] = pd.to_numeric(
        coalesce_series(
            frame,
            (
                "gross_price_usd",
                "current_price_usd",
            ),
        ),
        errors="coerce",
    )

    # USD eBay and Gripsweat sales that do not state a tax use 6.25%
    # of the accepted price. Other currencies keep the stored tax.
    # A tax already stored on the row stays as it is.
    needs_tax = (
        frame["marketplace"].str.casefold().isin(["ebay", "gripsweat"])
        & frame["currency_display"].str.upper().eq("USD")
        & frame["hammer_local"].notna()
        & (frame["tax_local"].isna() | frame["tax_local"].eq(0))
    )
    if needs_tax.any():
        tax = (
            frame.loc[needs_tax, "hammer_local"] * float(EBAY_US_TAX_RATE)
        ).round(2)
        frame.loc[needs_tax, "tax_local"] = tax
        frame.loc[needs_tax, "total_local"] = (
            frame.loc[needs_tax, "hammer_local"] + tax
        )
        usd_sale = frame.loc[needs_tax, "currency_display"].str.upper().eq("USD")
        usd_index = usd_sale[usd_sale].index
        frame.loc[usd_index, "tax_usd_display"] = frame.loc[usd_index, "tax_local"]
        frame.loc[usd_index, "total_usd"] = frame.loc[usd_index, "total_local"]
        frame.loc[usd_index, "hammer_usd"] = frame.loc[usd_index, "hammer_local"]
        converted = needs_tax & ~frame["currency_display"].str.upper().eq("USD")
        converted = converted & frame["hammer_usd"].notna()
        if converted.any():
            usd_tax = (
                frame.loc[converted, "hammer_usd"] * float(EBAY_US_TAX_RATE)
            ).round(2)
            frame.loc[converted, "tax_usd_display"] = usd_tax
            frame.loc[converted, "total_usd"] = (
                frame.loc[converted, "hammer_usd"] + usd_tax
            )

    frame["buyout_usd"] = pd.to_numeric(
        coalesce_series(
            frame,
            ("buyout_price_usd",),
        ),
        errors="coerce",
    )

    frame["bid_count_display"] = pd.to_numeric(
        coalesce_series(
            frame,
            ("bid_count",),
        ),
        errors="coerce",
    )

    frame["media_display"] = coalesce_series(
        frame,
        (
            "effective_media_type",
            "manual_media_type",
            "auto_media_type",
            "media_type",
        ),
    ).map(clean_text)

    frame["catalog_display"] = coalesce_series(
        frame,
        (
            "effective_catalog_number",
            "manual_catalog_number",
            "auto_catalog_number",
            "catalog_number",
        ),
    ).map(clean_text)

    frame["matrix_display"] = coalesce_series(
        frame,
        (
            "effective_matrix_number",
            "matrix_number",
        ),
    ).map(clean_text)

    catalog_fills: list[str] = []
    for catalog, matrix, title in zip(
        frame["catalog_display"],
        frame["matrix_display"],
        frame["title"],
        strict=True,
    ):
        catalog_fills.append(
            display_matrix_catalog(
                stored_catalog=catalog,
                stored_matrix=matrix,
                title=title,
            )
        )
    frame["catalog_display"] = catalog_fills

    frame["label_display"] = coalesce_series(
        frame,
        (
            "effective_label",
            "label",
        ),
    ).map(clean_text)
    if "discogs_shortlist" in frame.columns:
        missing_label = frame["label_display"].map(clean_text) == ""
        frame.loc[missing_label, "label_display"] = frame.loc[
            missing_label,
            "discogs_shortlist",
        ].map(shortlist_preview_label)

    pressing_years = coalesce_series(
        frame,
        ("effective_release_year",),
    )
    titles = (
        frame["title"]
        if "title" in frame.columns
        else pd.Series("", index=frame.index)
    )
    pressing_kinds = (
        frame["effective_pressing_type"]
        if "effective_pressing_type" in frame.columns
        else pd.Series("", index=frame.index)
    )
    frame["release_year_display"] = [
        pressing_menu_year(
            pressing_year=year,
            title=title,
            pressing_type=kind,
        )
        for year, title, kind in zip(
            pressing_years,
            titles,
            pressing_kinds,
            strict=False,
        )
    ]

    frame["identity_status_display"] = coalesce_series(
        frame,
        ("identity_status",),
    ).map(
        lambda value: {
            "filled_auto": "Filled",
            "filled_manual": "Filled",
            "needs_review": "Needs review",
            "unmatched": "Unmatched",
        }.get(clean_text(value), clean_text(value) or "Unmatched")
    )

    identity_changed = coalesce_series(
        frame,
        ("identity_status_changed_at", "identity_filled_at"),
    )
    frame["identity_updated_display"] = identity_changed.map(
        lambda value: "Updated" if pd.notna(value) and str(value).strip() else ""
    )

    frame["listing_image_url"] = coalesce_series(
        frame,
        ("image_url",),
    ).map(clean_text)

    frame["discogs_thumb_url"] = coalesce_series(
        frame,
        ("discogs_thumb_url",),
    ).map(clean_text)
    identity_values = coalesce_series(
        frame,
        ("identity_status",),
    ).map(clean_text)
    unmatched = identity_values.eq("unmatched")
    frame.loc[unmatched, "discogs_thumb_url"] = ""

    frame["region_display"] = coalesce_series(
        frame,
        (
            "effective_region",
            "manual_region",
            "auto_region",
        ),
    ).map(clean_text)

    frame["verdict_display"] = coalesce_series(
        frame,
        (
            "effective_verdict",
            "manual_verdict",
            "auto_verdict",
        ),
    ).map(clean_text)

    frame["detail_status_display"] = coalesce_series(
        frame,
        (
            "detail_status",
            "auction_status",
        ),
    ).map(clean_text)

    frame["in_collection_display"] = coalesce_series(
        frame,
        (
            "collector_in_collection",
            "in_collection",
            "collector_manual_purchased",
            "manual_purchased",
        ),
    ).map(as_boolean)

    frame["pressing_override"] = coalesce_series(
        frame,
        (
            "collector_manual_pressing_group",
            "manual_pressing_group",
        ),
    ).map(clean_text)

    if "collector_manual_sale_type" in frame.columns:
        sale_manual = frame["collector_manual_sale_type"]
    elif "manual_sale_type" in frame.columns:
        sale_manual = frame["manual_sale_type"]
    else:
        sale_manual = [None] * len(frame)
    auction_formats = (
        frame["auction_format"]
        if "auction_format" in frame.columns
        else [None] * len(frame)
    )
    frame["sale_type_display"] = [
        derive_sale_type(
            manual_value=manual,
            title=title,
            starting_price=starting,
            bid_count=bids,
            buyout_price=buyout,
            stored_format=stored_format,
        )
        for manual, title, starting, bids, buyout, stored_format in zip(
            sale_manual,
            frame["title"],
            frame["starting_local"],
            frame["bid_count_display"],
            frame["buyout_local"],
            auction_formats,
            strict=True,
        )
    ]

    return frame


def complete_review_records(
    frame: pd.DataFrame,
) -> pd.DataFrame:
    """Media chips, progress, and pressing keys after the tracked filter."""
    if frame is None or frame.empty:
        return frame

    frame = place_review_media(frame)
    if "job_lot" in frame.columns and "identity_status_display" in frame.columns:
        frame.loc[
            frame["job_lot"].fillna(False).astype(bool),
            "identity_status_display",
        ] = "Lot"

    # Only columns review_progress / lot_fields_still_open read — full
    # to_dict over 200+ columns was a major first-paint cost.
    progress_columns = [
        name
        for name in (
            "title",
            "job_lot",
            "identity_status",
            "media_type",
            "media_display",
            "collector_updated_at",
            "identity_status_changed_at",
            "identity_filled_at",
            "seller_report_updated_at",
            "seller_report_text",
            "manual_media_type",
            "manual_catalog_number",
            "manual_region",
            "manual_disc_count",
            "manual_pressing_type",
            "manual_pressing_group",
            "manual_condition_media",
            "manual_condition_cover",
            "manual_obi",
            "manual_insert_present",
            "manual_poster_present",
            "manual_sealed",
            "manual_completeness_notes",
            "manual_collector_notes",
            "manual_verdict",
            "manual_importance_score",
            "manual_bulk_lot",
            "collector_manual_media_type",
            "collector_manual_disc_count",
            "collector_manual_condition_cover",
            "collector_manual_condition_media",
            "collector_manual_verdict",
            "collector_manual_bulk_lot",
            "collector_manual_lot_piece_count",
            "manual_lot_piece_count",
            "lot_piece_count",
            "effective_media_type",
            "effective_catalog_number",
            "effective_disc_count",
            "effective_condition_cover",
            "effective_condition_media",
            "effective_verdict",
            "effective_bulk_lot",
        )
        if name in frame.columns
    ]
    progress_frame = frame.loc[:, progress_columns]
    if isinstance(progress_frame, pd.DataFrame) and progress_frame.columns.duplicated().any():
        progress_frame = progress_frame.loc[
            :,
            ~progress_frame.columns.duplicated(keep="last"),
        ]
    recent_rows = progress_frame.to_dict(orient="records")
    progress_marks: list[str] = []
    progress_labels: list[str] = []
    progress_details: list[str] = []
    progress_times: list[Any] = []
    shared_saves = mass_saved_stamps(frame)
    for row in recent_rows:
        glyph, label, detail = review_progress(row, ignore_times=shared_saves)
        mark, recent_detail, when = recent_change_facts(
            [
                ("Seller report", row.get("seller_report_updated_at")),
                ("Identity", row.get("identity_status_changed_at")),
                ("Identity", row.get("identity_filled_at")),
                ("Saved", row.get("collector_updated_at")),
            ]
        )
        if glyph and recent_detail:
            detail = f"{detail}. {recent_detail}"
        elif not glyph and mark and label != PROGRESS_NOT_DONE:
            glyph = mark
            detail = recent_detail
        progress_marks.append(glyph)
        progress_labels.append(label)
        progress_details.append(detail)
        progress_times.append(when if when is not None else pd.NaT)
    frame["recent_change_display"] = progress_marks
    frame["review_progress"] = progress_labels
    frame["recent_change_detail"] = progress_details
    frame["recent_change_at"] = progress_times

    frame["pressing_token"] = [
        (
            ""
            if job_lot and not override
            else derive_pressing_token(
                override=override,
                catalog_number=catalog,
                title=title,
            )
        )
        for job_lot, override, catalog, title in zip(
            frame["job_lot"],
            frame["pressing_override"],
            frame["catalog_display"],
            frame["title"],
            strict=True,
        )
    ]

    listing_source_counts = frame.groupby("listing_id")["marketplace"].transform(
        "nunique"
    )
    token_counts = pd.Series(0, index=frame.index, dtype="int64")
    has_token = frame["pressing_token"].astype(str).str.strip() != ""
    if bool(has_token.any()):
        counts = frame.loc[has_token, "pressing_token"].value_counts()
        token_counts.loc[has_token] = (
            frame.loc[has_token, "pressing_token"].map(counts).astype("int64")
        )
    overlap_notes: list[str] = []
    for job, sources, token, shared in zip(
        frame["job_lot"],
        listing_source_counts.fillna(1),
        frame["pressing_token"],
        token_counts,
        strict=True,
    ):
        if job:
            overlap_notes.append("")
        elif int(sources) > 1:
            overlap_notes.append("Same listing")
        elif token and int(shared) > 1:
            overlap_notes.append("Shared pressing")
        else:
            overlap_notes.append("")
    frame["overlap_display"] = overlap_notes

    pressing_key_rows = frame.loc[
        :,
        [
            name
            for name in (
                "job_lot",
                "pressing_override",
                "discogs_release_id",
                "pressing_token",
                "artist_display",
                "media_display",
            )
            if name in frame.columns
        ],
    ]
    if pressing_key_rows.columns.duplicated().any():
        pressing_key_rows = pressing_key_rows.loc[
            :,
            ~pressing_key_rows.columns.duplicated(keep="last"),
        ]
    frame["pressing_group_key"] = [
        derive_pressing_group_key(row)
        for row in pressing_key_rows.to_dict(orient="records")
    ]

    frame = omit_no_bid_auctions(frame)

    frame.sort_values(
        by=[
            "closing_display",
            "listing_id",
        ],
        ascending=[
            False,
            True,
        ],
        na_position="last",
        inplace=True,
    )

    frame.reset_index(
        drop=True,
        inplace=True,
    )

    return frame


def optional_selectbox(
    label: str,
    options: tuple[str, ...],
    current_value: Any,
    *,
    key: str,
    format_func: Any = None,
    help: str | None = None,
    on_change: Any = None,
) -> str:
    """Render a selectbox with an automatic NULL option."""
    current = clean_text(
        current_value
    )

    selected = current or options[0]

    if selected not in options:
        dynamic_options = (
            options[0],
            selected,
            *options[1:],
        )
    else:
        dynamic_options = options

    extra: dict[str, Any] = {}
    if format_func is not None:
        extra["format_func"] = format_func
    if help:
        extra["help"] = help
    if on_change is not None:
        extra["on_change"] = on_change

    return st.selectbox(
        label,
        dynamic_options,
        index=dynamic_options.index(
            selected
        ),
        key=key,
        **extra,
    )


def automatic_widget_key(key: str, manual: Any, automatic: Any) -> str:
    """Keep a saved choice. A new automatic fact gets a fresh widget."""
    if not is_missing(manual):
        return key
    if is_missing(automatic):
        token = "auto"
    elif isinstance(automatic, str):
        token = clean_text(automatic) or "auto"
    else:
        token = "yes" if as_boolean(automatic) else "no"
    return f"{key}:{token}"


def tri_state_selectbox(
    label: str,
    current_value: Any,
    *,
    key: str,
    help: str | None = None,
    disabled: bool = False,
) -> str:
    """Render an Automatic, Yes, or No selector."""
    if is_missing(current_value):
        selected = "Automatic / unset"
    elif as_boolean(current_value):
        selected = "Yes"
    else:
        selected = "No"

    extra: dict[str, Any] = {}
    if help:
        extra["help"] = help
    return st.selectbox(
        label,
        TRI_STATE_OPTIONS,
        index=TRI_STATE_OPTIONS.index(
            selected
        ),
        key=key,
        disabled=disabled,
        **extra,
    )


def tri_state_value(
    selected: str,
) -> bool | None:
    """Convert a tri-state selection to a database scalar."""
    if selected == "Yes":
        return True

    if selected == "No":
        return False

    return None


def nullable_choice(
    selected: str,
) -> str | None:
    """Convert the automatic option to NULL."""
    if selected == "Automatic / unset":
        return None

    return selected


def nullable_text(
    value: Any,
) -> str | None:
    """Convert blank text to NULL."""
    cleaned = clean_text(
        value
    )

    return cleaned or None


def format_money(
    value: Any,
    currency: str,
) -> str:
    """Format a local-currency value."""
    number = safe_float(
        value
    )

    if number is None:
        return "—"

    code = clean_text(
        currency
    ) or "USD"

    if code == "USD":
        return f"${number:,.2f}"

    if code == "JPY":
        return f"¥{number:,.0f}"

    return f"{number:,.2f} {code}"


def format_usd(
    value: Any,
) -> str:
    """Format a normalized USD value."""
    number = safe_float(
        value
    )

    if number is None:
        return "—"

    return f"${number:,.2f}"


def format_datetime(
    value: Any,
) -> str:
    """Format a timestamp for display."""
    timestamp = pd.to_datetime(
        value,
        errors="coerce",
        utc=True,
    )

    if pd.isna(timestamp):
        return "—"

    return timestamp.strftime(
        "%Y-%m-%d %H:%M"
    )


def set_notification(
    message: str,
) -> None:
    """Persist a success notification across a rerun."""
    st.session_state[
        "_collector_notification"
    ] = message


def render_pending_notification() -> None:
    """Render a pending save notification."""
    message = st.session_state.pop(
        "_collector_notification",
        None,
    )

    if message:
        st.success(
            message,
            icon="✅",
        )
        st.toast(
            message,
            icon="✅",
        )


def invalidate_review_records() -> None:
    """Drop the Review dataset cache and any save-time display patches."""
    load_records.clear()
    st.session_state.pop(REVIEW_SAVE_PATCHES_KEY, None)


def remember_review_save_patch(
    identity: str,
    **fields: Any,
) -> None:
    """Overlay one row’s display fields without rebuilding load_records."""
    key = clean_text(identity)
    if not key:
        return
    bag = st.session_state.setdefault(REVIEW_SAVE_PATCHES_KEY, {})
    merged = dict(bag.get(key) or {})
    for name, value in fields.items():
        if value is None:
            continue
        if name == "effective_release_year":
            value = patch_release_year(value)
            if value is None:
                continue
        merged[name] = value
    bag[key] = merged


def apply_review_save_patches(
    frame: pd.DataFrame,
) -> pd.DataFrame:
    """Apply in-session save overlays so the table updates without a 5s reload."""
    bag = st.session_state.get(REVIEW_SAVE_PATCHES_KEY) or {}
    if not bag or frame is None or frame.empty:
        return frame
    if "marketplace" not in frame.columns or "listing_id" not in frame.columns:
        return frame
    out = frame.copy()
    marketplaces = out["marketplace"].map(clean_text).str.casefold()
    listing_ids = out["listing_id"].map(clean_text)
    for index, market, lid in zip(
        out.index,
        marketplaces,
        listing_ids,
        strict=True,
    ):
        patch = bag.get(listing_identity(market, lid))
        if not patch:
            continue
        for column, value in patch.items():
            if column not in out.columns:
                continue
            out.at[index, column] = coerce_review_patch_value(
                out[column],
                value,
            )
    return out


def _discogs_fill_key(identity: str) -> str:
    return f"{DISCOGS_FILL_KEY_PREFIX}{clean_text(identity)}"


def _pressing_type_from_discogs_fill(fill: dict[str, Any]) -> str | None:
    """Oldest Discogs year for the title is first pressing; never default STANDARD."""
    year = patch_release_year(fill.get("release_year"))
    earliest = patch_release_year(fill.get("original_release_year"))
    if earliest is None:
        earliest = year
    return date_pressing_type(
        generation=fill.get("generation"),
        format_detail=fill.get("format_detail"),
        release_year=year,
        earliest_year=earliest,
        title=fill.get("title") or fill.get("display_title"),
    )


def _region_from_discogs_country(country: Any) -> str | None:
    token = clean_text(country)
    if not token:
        return None
    folded = token.casefold()
    for option in REGION_OPTIONS:
        if option.casefold() == folded:
            return option
    if "japan" in folded or token in {"日本", "国内"}:
        return "Japan"
    if "hong kong" in folded or "香港" in token:
        return "Hong Kong"
    if "taiwan" in folded or "台湾" in token or "台灣" in token:
        return "Taiwan"
    return None


def merge_discogs_fill_into_row(
    selected: pd.Series,
    identity: str,
) -> pd.Series:
    """Paint Use-this fields onto the open row without reloading load_records."""
    fill = st.session_state.get(_discogs_fill_key(identity))
    if not isinstance(fill, dict) or not fill:
        return selected
    row = selected.copy()
    media = review_media_from_discogs(
        fill.get("format") or fill.get("format_detail"),
        media_type=fill.get("media_type"),
    )
    if media:
        row["effective_media_type"] = media
        row["media_type"] = media
        row["media_display"] = MEDIA_OPTION_LABELS.get(media, media)
    catalog = clean_text(fill.get("catalog_number"))
    if catalog:
        row["effective_catalog_number"] = catalog
        row["catalog_number"] = catalog
        row["catalog_display"] = catalog
    region = clean_text(fill.get("region")) or _region_from_discogs_country(
        fill.get("country")
    )
    if region:
        row["effective_region"] = region
        row["region_display"] = region
    disc_count = safe_int(fill.get("disc_count"))
    if disc_count and disc_count > 0:
        row["effective_disc_count"] = disc_count
    year = patch_release_year(fill.get("release_year"))
    if year is not None:
        row["effective_release_year"] = year
        row["release_year_display"] = str(year)
    original_year = patch_release_year(fill.get("original_release_year"))
    if original_year is not None:
        row["original_release_year"] = original_year
    pressing = _pressing_type_from_discogs_fill(fill)
    if pressing:
        row["effective_pressing_type"] = pressing
    thumb = clean_text(fill.get("discogs_thumb_url"))
    if thumb:
        row["discogs_thumb_url"] = thumb
    labels = fill.get("label_names") or fill.get("label")
    if isinstance(labels, str):
        labels = [labels]
    if isinstance(labels, (list, tuple)):
        label_names = [
            clean_text(item) for item in labels if clean_text(item)
        ]
        if label_names:
            row["label_display"] = label_names[0]
            row["effective_label"] = label_names[0]
    row["identity_status"] = clean_text(fill.get("identity_status")) or "filled_manual"
    row["identity_status_display"] = "Filled"
    if fill.get("pressing_id") is not None:
        row["pressing_id"] = fill["pressing_id"]
    return row


def save_collector_record(
    account_id: str,
    user_id: str,
    marketplace: str,
    listing_id: str,
    values: dict[str, Any],
) -> int:
    """Insert or update one collector override owned by an account."""
    columns = set(
        relation_columns(
            "warehouse",
            "auction_collector",
        )
    )

    if "account_id" not in columns:
        raise RuntimeError(
            "Phase D account scoping is not installed for "
            "warehouse.auction_collector."
        )

    allowed_values = {
        column_name: value
        for column_name, value in values.items()
        if (
            column_name in columns
            and column_name
            not in {
                "account_id",
                "marketplace",
                "listing_id",
            }
        )
    }
    write_aliases = {
        "in_collection": "manual_purchased",
        "purchase_date": "manual_purchase_date",
        "purchase_price": "manual_purchase_price",
        "purchase_currency": "manual_purchase_currency",
    }
    for source_name, dest_name in write_aliases.items():
        if source_name not in values:
            continue
        if dest_name in columns and dest_name not in allowed_values:
            allowed_values[dest_name] = values[source_name]

    with account_transaction(
        get_engine(),
        account_id=account_id,
        user_id=user_id,
    ) as connection:
        visible = connection.execute(
            text(
                """
                SELECT 1
                FROM account.auction_listing
                WHERE account_id = CAST(:account_id AS uuid)
                  AND lower(btrim(marketplace)) =
                      lower(btrim(:marketplace))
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
                    account_id,
                    marketplace,
                    listing_id
                )
                VALUES (
                    CAST(:account_id AS uuid),
                    CAST(:marketplace AS character varying),
                    CAST(:listing_id AS character varying)
                )
                ON CONFLICT (
                    account_id,
                    marketplace,
                    listing_id
                )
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

        assignments = [
            (
                f"{quote_identifier(column_name)} "
                f"= :{column_name}"
            )
            for column_name in allowed_values
        ]

        if "updated_at" in columns:
            assignments.append(
                "updated_at = now()"
            )

        if not assignments:
            return 0

        parameters = {
            **allowed_values,
            "account_id": account_id,
            "marketplace": marketplace,
            "listing_id": listing_id,
        }

        result = connection.execute(
            text(
                f"""
                UPDATE warehouse.auction_collector
                SET {", ".join(assignments)}
                WHERE account_id = CAST(:account_id AS uuid)
                  AND marketplace = :marketplace
                  AND listing_id = :listing_id
                """
            ),
            parameters,
        )

        return result.rowcount


def mark_listing_matched(
    account_id: str,
    user_id: str,
    marketplace: str,
    listing_id: str,
) -> int:
    """Move a filled sale to Matched without a Discogs release.

    The catalog and grades saved on the form are the identity. Discogs is
    not the only catalog, so a sale can be matched from the listing itself.
    """
    with account_transaction(
        get_engine(),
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
        result = connection.execute(
            text(
                """
                UPDATE warehouse.auction
                SET identity_status = 'filled_manual',
                    identity_source = 'listing',
                    identity_filled_at = COALESCE(identity_filled_at, now()),
                    identity_status_changed_at = now()
                WHERE lower(btrim(marketplace)) = lower(btrim(:marketplace))
                  AND listing_id = :listing_id
                  AND identity_status IN ('unmatched', 'needs_review')
                """
            ),
            {
                "marketplace": marketplace,
                "listing_id": listing_id,
            },
        )
        return int(result.rowcount or 0)


FILTER_WIDGET_KEYS = {
    "marketplace": "collector_filter_marketplace",
    "search": "collector_filter_search",
    "seller": "collector_filter_seller",
    "recent_only": "collector_filter_recent_only",
    "filter_dates": "collector_filter_dates",
    "activity_from": "collector_filter_activity_from",
    "activity_through": "collector_filter_activity_through",
    "verdict": "collector_filter_verdict",
    "scene": "collector_filter_scene",
    "media_type": "collector_filter_media_type",
    "media_group": "collector_filter_media_group",
    "identity": "collector_filter_identity",
    "purchase": "collector_filter_purchase",
    "sale_type": "collector_filter_sale_type",
    "enable_price": "collector_filter_enable_price",
    "price_basis": "collector_filter_price_basis",
    "minimum_price": "collector_filter_minimum_price",
    "maximum_price": "collector_filter_maximum_price",
    "page_size": "collector_filter_page_size",
}


def _increment_table_selection_revision() -> None:
    """Force a fresh table widget while preserving stable selection."""
    st.session_state[
        TABLE_SELECTION_REVISION_KEY
    ] = (
        int(
            st.session_state.get(
                TABLE_SELECTION_REVISION_KEY,
                0,
            )
        )
        + 1
    )


def _reset_listing_results() -> None:
    """Reset pagination and table identity after filter changes."""
    st.session_state["_listing_page"] = 1
    st.session_state["_filter_revision"] = (
        int(
            st.session_state.get(
                "_filter_revision",
                0,
            )
        )
        + 1
    )
    _increment_table_selection_revision()


def _media_group_changed() -> None:
    """Keep the Lots chip and the Lot work pile in sync."""
    media = st.session_state.get(
        FILTER_WIDGET_KEYS["media_group"],
        MEDIA_GROUP_ALL_MUSIC,
    ) or MEDIA_GROUP_ALL_MUSIC
    identity_key = FILTER_WIDGET_KEYS["identity"]
    if media == MEDIA_GROUP_LOTS:
        st.session_state[identity_key] = "Lot"
    elif st.session_state.get(identity_key) == "Lot":
        st.session_state[identity_key] = IDENTITY_QUEUE_ALL
    st.session_state.pop("_unmatched_kept_identities", None)
    _reset_listing_results()


def _identity_queue_changed() -> None:
    """Jump the table onto the selected Discogs pile, including parked lots."""
    selected = st.session_state.get(
        FILTER_WIDGET_KEYS["identity"],
        IDENTITY_QUEUE_ALL,
    ) or IDENTITY_QUEUE_ALL
    media_key = FILTER_WIDGET_KEYS["media_group"]
    if selected == "Lot":
        st.session_state[media_key] = MEDIA_GROUP_LOTS
    elif (
        selected != IDENTITY_QUEUE_ALL
        and st.session_state.get(media_key) == MEDIA_GROUP_LOTS
    ):
        st.session_state[media_key] = MEDIA_GROUP_ALL_MUSIC
    st.session_state.pop("_unmatched_kept_identities", None)
    _reset_listing_results()


def _current_listing_identity() -> str | None:
    """Return the stable identity selected for review."""
    value = st.session_state.get(
        SELECTED_LISTING_KEY
    )

    if not value:
        return None

    return str(value)


def _set_listing_identity(
    identity: str,
    *,
    synchronize_jump: bool,
) -> None:
    """Select one stable listing identity."""
    st.session_state[
        SELECTED_LISTING_KEY
    ] = identity

    if synchronize_jump:
        st.session_state[
            PENDING_JUMP_LISTING_KEY
        ] = identity


def _remaining_unchecked_after_save(saved_identity: str) -> set[str]:
    """Pile identities still lacking ✓ after the just-saved row is patched."""
    pile = [
        str(item)
        for item in st.session_state.get("_review_pile_identities") or []
    ]
    frame = st.session_state.get("_review_pile_progress_frame")
    if frame is None:
        return {item for item in pile if item != saved_identity}
    patched = apply_review_save_patches(frame)
    remaining = unchecked_review_identities(pile, patched)
    remaining.discard(str(saved_identity))
    return remaining


def _discogs_defer_key(identity: str) -> str:
    return f"_discogs_defer_until_interact:{clean_text(identity)}"


def defer_discogs_until_interact(identity: str) -> None:
    key = clean_text(identity)
    if key:
        st.session_state[_discogs_defer_key(key)] = True


def discogs_deferred(identity: str) -> bool:
    return bool(st.session_state.get(_discogs_defer_key(identity)))


def clear_discogs_defer(identity: str) -> None:
    st.session_state.pop(_discogs_defer_key(identity), None)


def _advance_to_neighbor(
    identity: str,
    *,
    remaining: set[str] | None = None,
) -> str:
    """Open the row below this listing. The row above, when this one is last."""
    pile = [
        str(item)
        for item in st.session_state.get("_review_pile_identities") or []
    ]
    neighbor = next_open_listing(pile, identity, remaining)
    if not neighbor:
        return ""
    moved = "below" if pile.index(neighbor) > pile.index(identity) else "above"
    _set_listing_identity(
        neighbor,
        synchronize_jump=True,
    )
    defer_discogs_until_interact(neighbor)
    log_review_save_timing(
        "discogs_autostart",
        identity=neighbor,
        deferred=True,
    )
    st.session_state["_focus_saved_listing_page"] = True
    _increment_table_selection_revision()
    return moved


def _request_clear_listing_identity() -> None:
    """Clear selection on the next clean rerun."""
    st.session_state.pop(
        SELECTED_LISTING_KEY,
        None,
    )
    st.session_state.pop(
        PENDING_JUMP_LISTING_KEY,
        None,
    )
    st.session_state[
        RESET_JUMP_LISTING_KEY
    ] = True
    _increment_table_selection_revision()


def _listing_identity_series(
    dataframe: pd.DataFrame,
) -> pd.Series:
    """Return stable identities for a listing dataframe."""
    return pd.Series(
        [
            listing_identity(
                marketplace,
                listing_id,
            )
            for marketplace, listing_id in zip(
                dataframe["marketplace"],
                dataframe["listing_id"],
            )
        ],
        index=dataframe.index,
        dtype="string",
    )


def _listing_position(
    dataframe: pd.DataFrame,
    identity: str,
) -> int | None:
    """Return the positional index of a stable identity."""
    identities = _listing_identity_series(
        dataframe
    )
    matches = identities[identities.astype(str) == str(identity)]

    if matches.empty:
        return None

    return int(
        dataframe.index.get_loc(
            matches.index[0]
        )
    )


def _selected_listing_row(
    dataframe: pd.DataFrame,
) -> pd.Series | None:
    """Resolve the selected identity against current filtered rows."""
    identity = _current_listing_identity()

    if identity is None:
        return None

    position = _listing_position(
        dataframe,
        identity,
    )

    if position is None:
        return None

    return dataframe.iloc[position]


def _selection_rows(
    event: Any,
) -> list[int]:
    """Extract selected row positions from a Streamlit event."""
    selection = getattr(
        event,
        "selection",
        None,
    )

    if selection is None:
        try:
            selection = event["selection"]
        except (
            KeyError,
            TypeError,
        ):
            return []

    rows = getattr(
        selection,
        "rows",
        None,
    )

    if rows is None:
        try:
            rows = selection["rows"]
        except (
            KeyError,
            TypeError,
        ):
            return []

    return [
        int(row)
        for row in rows
    ]


def _prepare_jump_widget(
    valid_identities: set[str],
) -> None:
    """Synchronize pending selection before rendering its widget."""
    if st.session_state.pop(
        RESET_JUMP_LISTING_KEY,
        False,
    ):
        st.session_state.pop(
            JUMP_LISTING_KEY,
            None,
        )

    pending = st.session_state.pop(
        PENDING_JUMP_LISTING_KEY,
        None,
    )

    if pending in valid_identities:
        st.session_state[
            JUMP_LISTING_KEY
        ] = pending

    selected = _current_listing_identity()

    if (
        selected in valid_identities
        and JUMP_LISTING_KEY
        not in st.session_state
    ):
        st.session_state[
            JUMP_LISTING_KEY
        ] = selected

    widget_value = st.session_state.get(
        JUMP_LISTING_KEY
    )

    if widget_value not in valid_identities:
        st.session_state.pop(
            JUMP_LISTING_KEY,
            None,
        )


def render_listing_jump(
    dataframe: pd.DataFrame,
    page_size: int,
    *,
    open_records: pd.DataFrame | None = None,
) -> None:
    """Render a searchable sidebar jump control."""
    identities = _listing_identity_series(
        dataframe
    ).tolist()
    valid_identities = set(
        identities
    )

    selected = _current_listing_identity()

    if (
        selected is not None
        and selected not in valid_identities
    ):
        # Use this moves a sale onto Matched. Keep the editor open so
        # condition can be filled after the Discogs choice.
        still_open = listing_stays_open(
            selected,
            in_filter=False,
            in_sales=(
                open_records is not None
                and _listing_position(open_records, selected) is not None
            ),
        )
        st.session_state["_editor_outside_filter"] = still_open
        if not still_open:
            _request_clear_listing_identity()
            selected = None
    else:
        st.session_state["_editor_outside_filter"] = False

    _prepare_jump_widget(
        valid_identities
    )

    labels = {
        identity:
            listing_option_label(
                marketplace=row.marketplace,
                listing_id=row.listing_id,
                seller=row.seller,
                title=row.title,
            )
        for identity, row in zip(
            identities,
            dataframe.itertuples(
                index=False,
            ),
        )
    }

    with st.sidebar:
        st.divider()
        st.subheader(
            "Choose a listing"
        )
        st.caption(
            "Search by marketplace, listing ID, seller, or title."
        )

        choice = st.selectbox(
            "Find a listing",
            identities,
            index=None,
            placeholder=(
                "Search ID, seller, or title…"
            ),
            format_func=labels.__getitem__,
            key=JUMP_LISTING_KEY,
        )

        if choice:
            st.caption(
                f"Selected: {labels[choice]}"
            )

    if (
        choice
        and choice != selected
    ):
        _set_listing_identity(
            choice,
            synchronize_jump=False,
        )

        position = _listing_position(
            dataframe,
            choice,
        )

        if position is not None:
            st.session_state[
                "_listing_page"
            ] = (
                position
                // page_size
                + 1
            )

        _increment_table_selection_revision()
        st.rerun()


def _marketplace_changed() -> None:
    """Reset marketplace-dependent controls and rerender immediately."""
    for key_name in (
        "activity_from",
        "activity_through",
        "verdict",
        "scene",
        "media_type",
        "identity",
        "sale_type",
        "minimum_price",
        "maximum_price",
    ):
        st.session_state.pop(
            FILTER_WIDGET_KEYS[key_name],
            None,
        )

    _reset_listing_results()




SALE_TYPE_DISPLAY_LABELS: dict[str, str] = {
    "ALL": "All sale types",
    "AUCTION_WITH_BUYOUT": "Auction with buyout",
    "ARCHIVE": "Archive",
    "FIXED": "Fixed price",
    "FIXED_PRICE": "Fixed price",
    "FIXEDPRICE": "Fixed price",
    "BUY_IT_NOW": "Fixed price",
    "BUYITNOW": "Fixed price",
    "BIN": "Fixed price",
    "OBO": "Best Offer (OBO)",
    "BEST_OFFER": "Best Offer (OBO)",
    "BESTOFFER": "Best Offer (OBO)",
    "MAKE_OFFER": "Best Offer (OBO)",
    "UNKNOWN": "Unspecified",
    "UNSPECIFIED": "Unspecified",
    "NONE": "Unspecified",
    "": "Unspecified",
}


def format_sale_type(value: object) -> str:
    """Return a product-facing label for an internal sale-type value."""

    raw_value = str(
        value
    ).strip()

    normalized = (
        raw_value
        .upper()
        .replace(
            "-",
            "_",
        )
        .replace(
            " ",
            "_",
        )
    )

    return SALE_TYPE_DISPLAY_LABELS.get(
        normalized,
        raw_value.replace(
            "_",
            " ",
        ).title(),
    )

def apply_filters(
    dataframe: pd.DataFrame,
) -> tuple[pd.DataFrame, str, pd.DataFrame, pd.DataFrame]:
    """Render sidebar filters and return sales, page size, the pre-queue set, and 0-bid history."""
    with st.sidebar:
        st.header(
            "Find listings"
        )

        marketplaces = [
            "all",
            *sorted(
                value
                for value in dataframe[
                    "marketplace"
                ].dropna().unique()
                if value
            ),
        ]

        marketplace = st.selectbox(
            "Marketplace",
            marketplaces,
            key=FILTER_WIDGET_KEYS[
                "marketplace"
            ],
            on_change=_marketplace_changed,
        )

        marketplace_rows = dataframe

        if marketplace != "all":
            marketplace_rows = dataframe[
                dataframe["marketplace"]
                == marketplace
            ]

        search_text = st.text_input(
            "Search",
            placeholder=(
                "Title, ID, matrix, seller, artist"
            ),
            key=FILTER_WIDGET_KEYS[
                "search"
            ],
            on_change=_reset_listing_results,
        )

        seller_contains = st.text_input(
            "Seller",
            key=FILTER_WIDGET_KEYS[
                "seller"
            ],
            on_change=_reset_listing_results,
        )

        recent_only = st.checkbox(
            "Recently added only",
            key=FILTER_WIDGET_KEYS[
                "recent_only"
            ],
            on_change=_reset_listing_results,
        )

        filter_dates = st.checkbox(
            "Limit by activity date",
            key=FILTER_WIDGET_KEYS[
                "filter_dates"
            ],
            on_change=_reset_listing_results,
        )

        date_from = None
        date_through = None

        if filter_dates:
            valid_dates = (
                pd.to_datetime(
                    marketplace_rows[
                        "_activity_sort"
                    ],
                    errors="coerce",
                    utc=True,
                )
                .dropna()
            )

            default_from = (
                valid_dates.min().date()
                if not valid_dates.empty
                else date.today()
            )

            default_through = (
                valid_dates.max().date()
                if not valid_dates.empty
                else date.today()
            )

            date_columns = st.columns(2)

            with date_columns[0]:
                date_from = st.date_input(
                    "Activity from",
                    value=default_from,
                    key=FILTER_WIDGET_KEYS[
                        "activity_from"
                    ],
                    on_change=_reset_listing_results,
                )

            with date_columns[1]:
                date_through = st.date_input(
                    "Activity through",
                    value=default_through,
                    key=FILTER_WIDGET_KEYS[
                        "activity_through"
                    ],
                    on_change=_reset_listing_results,
                )

        verdicts = [
            "all",
            *sorted(
                value
                for value in marketplace_rows[
                    "verdict_display"
                ].dropna().unique()
                if value
            ),
        ]

        verdict = st.selectbox(
            "Review status",
            verdicts,
            key=FILTER_WIDGET_KEYS[
                "verdict"
            ],
            on_change=_reset_listing_results,
        )

        scene = st.selectbox(
            "Collection scene",
            SCENE_OPTIONS,
            key=FILTER_WIDGET_KEYS[
                "scene"
            ],
            on_change=_reset_listing_results,
            help=(
                "Main records shows LP, CD, cassette, and other music media. "
                "Magazines, prints, and video stay on their own scenes."
            ),
        )

        media_group = st.session_state.get(
            FILTER_WIDGET_KEYS["media_group"],
            MEDIA_GROUP_ALL_MUSIC,
        ) or MEDIA_GROUP_ALL_MUSIC
        if media_group == MEDIA_GROUP_LOTS:
            # A leftover format such as EP 7" was hiding the rest of the lot pile.
            st.session_state[FILTER_WIDGET_KEYS["media_type"]] = "all"

        media_types = [
            "all",
            *sorted(
                {
                    *(
                        value
                        for value in marketplace_rows[
                            "media_display"
                        ].dropna().unique()
                        if value
                    ),
                    "BULK_LOT",
                    *BULK_LOT_MEDIA,
                }
            ),
        ]

        media_type = st.selectbox(
            "Media type",
            media_types,
            format_func=lambda value: MEDIA_OPTION_LABELS.get(
                value,
                value,
            ),
            key=FILTER_WIDGET_KEYS[
                "media_type"
            ],
            on_change=_reset_listing_results,
        )

        purchase_filter = st.selectbox(
            "Collection status",
            (
                "all",
                "In collection",
                "Not in collection",
            ),
            key=FILTER_WIDGET_KEYS[
                "purchase"
            ],
            on_change=_reset_listing_results,
        )

        sale_types = [
            "all",
            *sorted(
                value
                for value in marketplace_rows[
                    "sale_type_display"
                ].dropna().unique()
                if value
            ),
        ]

        sale_type = st.selectbox(
            "Sale type",
            sale_types,
            key=FILTER_WIDGET_KEYS[
                "sale_type"
            ],
            on_change=_reset_listing_results,
            format_func=format_sale_type,
        )

        st.divider()

        enable_price_filter = st.checkbox(
            "Filter by price",
            key=FILTER_WIDGET_KEYS[
                "enable_price"
            ],
            on_change=_reset_listing_results,
        )

        price_basis = st.selectbox(
            "Price basis",
            (
                "USD normalized total",
                "Local total",
                "USD hammer before tax",
                "Local hammer before tax",
            ),
            disabled=not enable_price_filter,
            key=FILTER_WIDGET_KEYS[
                "price_basis"
            ],
            on_change=_reset_listing_results,
        )

        minimum_price = None
        maximum_price = None

        if enable_price_filter:
            price_column = {
                "USD normalized total":
                    "total_usd",
                "Local total":
                    "total_local",
                "USD hammer before tax":
                    "hammer_usd",
                "Local hammer before tax":
                    "hammer_local",
            }[price_basis]

            valid_prices = pd.to_numeric(
                marketplace_rows[
                    price_column
                ],
                errors="coerce",
            ).dropna()

            default_maximum = (
                float(valid_prices.max())
                if not valid_prices.empty
                else 0.0
            )

            price_columns = st.columns(2)

            with price_columns[0]:
                minimum_price = st.number_input(
                    "Minimum",
                    min_value=0.0,
                    value=0.0,
                    step=1.0,
                    key=FILTER_WIDGET_KEYS[
                        "minimum_price"
                    ],
                    on_change=_reset_listing_results,
                )

            with price_columns[1]:
                maximum_price = st.number_input(
                    "Maximum",
                    min_value=0.0,
                    value=default_maximum,
                    step=1.0,
                    key=FILTER_WIDGET_KEYS[
                        "maximum_price"
                    ],
                    on_change=_reset_listing_results,
                )

        page_size = st.selectbox(
            "Rows per page",
            PAGE_SIZE_OPTIONS,
            index=0,
            key=FILTER_WIDGET_KEYS[
                "page_size"
            ],
            on_change=_reset_listing_results,
            help=(
                "50 keeps AgGrid light. Raise only when you need a denser page."
            ),
        )

        if st.button(
            "Reload data",
            width="stretch",
            key="collector_refresh_database",
        ):
            invalidate_review_records()
            relation_columns.clear()
            review_relation.clear()
            _reset_listing_results()
            st.rerun()

    filtered = marketplace_rows.copy()

    if recent_only:
        filtered = filtered[
            filtered[
                "_is_recent_addition"
            ].fillna(False)
        ]

    if search_text.strip():
        needle = search_text.strip().lower()

        searchable = (
            filtered[
                [
                    "title",
                    "listing_id",
                    "seller",
                    "artist_display",
                    "catalog_display",
                    "pressing_token",
                ]
            ]
            .fillna("")
            .astype(str)
            .agg(" ".join, axis=1)
            .str.lower()
        )

        filtered = filtered[
            searchable.str.contains(
                needle,
                regex=False,
            )
        ]

    if seller_contains.strip():
        filtered = filtered[
            filtered["seller"]
            .fillna("")
            .str.contains(
                seller_contains.strip(),
                case=False,
                regex=False,
            )
        ]

    if filter_dates:
        activity_dates = pd.to_datetime(
            filtered[
                "_activity_sort"
            ],
            errors="coerce",
            utc=True,
        ).dt.date

        filtered = filtered[
            activity_dates.notna()
            & (
                activity_dates
                >= date_from
            )
            & (
                activity_dates
                <= date_through
            )
        ]

    if verdict != "all":
        filtered = filtered[
            filtered["verdict_display"]
            == verdict
        ]

    if media_type == "BULK_LOT":
        filtered = filtered[
            filtered["job_lot"].fillna(False).astype(bool)
            | filtered["media_display"].map(bulk_lot_media)
        ]
    elif media_type in BULK_LOT_MEDIA:
        filtered = filtered[
            filtered["media_display"].astype(str).eq(media_type)
        ]
    else:
        if scene != SCENE_ALL and media_group not in MEDIA_GROUPS_SKIP_SCENE:
            filtered = filtered[
                filtered["media_display"].map(
                    lambda value: media_matches_scene(
                        value,
                        scene,
                    )
                )
            ]

        if media_group != MEDIA_GROUP_EVERYTHING and not filtered.empty:
            filtered = filtered.loc[
                [
                    media_matches_group(
                        media,
                        media_group,
                        job_lot=bool(lot),
                    )
                    for media, lot in zip(
                        filtered["media_display"],
                        filtered["job_lot"],
                        strict=True,
                    )
                ]
            ]

        if media_type != "all":
            filtered = filtered[
                filtered["media_display"]
                == media_type
            ]

    lot_format = st.session_state.get(
        "collector_filter_lot_format",
        LOT_FORMAT_ALL,
    ) or LOT_FORMAT_ALL
    if (
        media_group == MEDIA_GROUP_LOTS
        and lot_format != LOT_FORMAT_ALL
        and "lot_format" in filtered.columns
        and not filtered.empty
    ):
        filtered = filtered.loc[filtered["lot_format"].eq(lot_format)]

    if purchase_filter == "In collection":
        filtered = filtered[
            filtered[
                "in_collection_display"
            ]
        ]
    elif purchase_filter == "Not in collection":
        filtered = filtered[
            ~filtered[
                "in_collection_display"
            ]
        ]

    if sale_type != "all":
        filtered = filtered[
            filtered["sale_type_display"]
            == sale_type
        ]

    if enable_price_filter:
        price_column = {
            "USD normalized total":
                "total_usd",
            "Local total":
                "total_local",
            "USD hammer before tax":
                "hammer_usd",
            "Local hammer before tax":
                "hammer_local",
        }[price_basis]

        prices = pd.to_numeric(
            filtered[price_column],
            errors="coerce",
        )

        filtered = filtered[
            prices.notna()
            & (
                prices
                >= minimum_price
            )
            & (
                prices
                <= maximum_price
            )
        ]

    queue = filtered
    lot_progress = st.session_state.get(
        "collector_filter_lot_progress",
        LOT_PROGRESS_ALL,
    ) or LOT_PROGRESS_ALL
    if lot_progress == PROGRESS_TOUCHED:
        lot_progress = PROGRESS_PROCESSED
    if lot_progress == PROGRESS_ADJUSTED:
        lot_progress = LOT_PROGRESS_ALL
    if (
        media_group == MEDIA_GROUP_LOTS
        and lot_progress != LOT_PROGRESS_ALL
        and "review_progress" in filtered.columns
        and not filtered.empty
    ):
        labels = filtered["review_progress"].fillna("")
        if lot_progress == PROGRESS_NOT_DONE:
            filtered = filtered.loc[labels.eq(PROGRESS_NOT_DONE)]
        elif lot_progress == PROGRESS_PROCESSED:
            filtered = filtered.loc[
                labels.isin([PROGRESS_PROCESSED, PROGRESS_TOUCHED])
            ]
        else:
            filtered = filtered.loc[labels.eq(lot_progress)]
    identity_queue = st.session_state.get(
        FILTER_WIDGET_KEYS["identity"],
        IDENTITY_QUEUE_ALL,
    ) or IDENTITY_QUEUE_ALL
    if identity_queue != IDENTITY_QUEUE_ALL and not filtered.empty:
        statuses = filtered.get(
            "identity_status_display",
            pd.Series("Unmatched", index=filtered.index),
        ).fillna("Unmatched")
        lots = (
            filtered["job_lot"]
            if "job_lot" in filtered.columns
            else pd.Series(False, index=filtered.index)
        )
        filtered = filtered.loc[
            [
                identity_matches_queue(
                    str(status),
                    identity_queue,
                    job_lot=bool(lot),
                )
                for status, lot in zip(statuses, lots, strict=True)
            ]
        ]

    history = no_bid_auction_rows(queue)
    return (
        sales_without_no_bid_auctions(filtered),
        str(page_size),
        sales_without_no_bid_auctions(queue),
        history,
    )



def render_media_group_pills() -> str:
    """Classify the table by media without hunting in the sidebar."""
    media_key = FILTER_WIDGET_KEYS["media_group"]
    if st.session_state.get(media_key) == MEDIA_GROUP_TWELVE:
        st.session_state[media_key] = MEDIA_GROUP_LP
    st.caption("Classify this view, then click a pile to filter the listings table")
    selected = st.pills(
        "Media",
        MEDIA_GROUP_OPTIONS,
        default=MEDIA_GROUP_ALL_MUSIC,
        key=media_key,
        on_change=_media_group_changed,
        label_visibility="collapsed",
    )
    if selected == MEDIA_GROUP_TWELVE:
        selected = MEDIA_GROUP_LP
    if (selected or MEDIA_GROUP_ALL_MUSIC) == MEDIA_GROUP_LOTS:
        st.pills(
            "Lot format",
            LOT_FORMAT_OPTIONS,
            default=LOT_FORMAT_ALL,
            key="collector_filter_lot_format",
            on_change=_reset_listing_results,
            label_visibility="collapsed",
        )
    return selected or MEDIA_GROUP_ALL_MUSIC


def _source_count_frame(dataframe: pd.DataFrame) -> pd.DataFrame:
    """Unique-sale chart counts for SOURCE_ORDER marketplaces."""
    counts = (
        dataframe.get(
            "source_display",
            pd.Series(dtype="object"),
        )
        .fillna("Other")
        .value_counts()
        .reindex(SOURCE_ORDER, fill_value=0)
    )
    return pd.DataFrame(
        {
            "Marketplace": list(counts.index),
            "Sales": [int(value) for value in counts.values],
        }
    )


def _open_lot_progress(progress: str) -> None:
    """Show finished lots, adjusted lots, or the ones still to do."""
    st.session_state["collector_filter_lot_progress"] = progress
    _reset_listing_results()


def _open_identity_pile(queue: str) -> None:
    """Filter the listings table to one Discogs work pile.

    This runs as a button callback, before the media control is drawn,
    so the Lots chip can change that control.
    """
    st.session_state[FILTER_WIDGET_KEYS["identity"]] = queue
    _identity_queue_changed()


def _identity_pile_counts(dataframe: pd.DataFrame) -> dict[str, int]:
    counts = (
        dataframe.get(
            "identity_status_display",
            pd.Series(dtype="object"),
        )
        .fillna("Unmatched")
        .value_counts()
    )
    return {
        "Filled": int(counts.get("Filled", 0)),
        "Needs review": int(counts.get("Needs review", 0)),
        "Unmatched": int(counts.get("Unmatched", 0)),
        "Lot": int(counts.get("Lot", 0)),
    }


def _render_identity_queue_cards(
    identity_frame: pd.DataFrame,
    *,
    view_label: str,
    lot_count: int = 0,
) -> None:
    """Clickable piles open the matching rows in the table. No charts to decode."""
    counts = _identity_pile_counts(identity_frame)
    filled = counts["Filled"]
    review = counts["Needs review"]
    unmatched = counts["Unmatched"]
    lots = counts["Lot"] or lot_count
    total = filled + review + unmatched
    if view_label == MEDIA_GROUP_LOTS:
        total = lots
    sources = _source_count_caption(identity_frame)
    selected = st.session_state.get(
        FILTER_WIDGET_KEYS["identity"],
        IDENTITY_QUEUE_ALL,
    ) or IDENTITY_QUEUE_ALL
    st.caption(
        f"{view_label} · click Unmatched or Need a decision to open that pile in the table"
    )
    if sources:
        st.caption(sources)
    piles = (
        (IDENTITY_QUEUE_ALL, "all", "All in this view", total),
        ("Filled", "matched", "Matched", filled),
        ("Needs review", "review", "Need a decision", review),
        ("Unmatched", "unmatched", "Unmatched", unmatched),
    )
    if view_label in {MEDIA_GROUP_ALL_MUSIC, MEDIA_GROUP_LOTS} or lots:
        piles = (*piles, ("Lot", "lots", "Lots", lots))
    if view_label == MEDIA_GROUP_LOTS:
        progress = (
            identity_frame["review_progress"].fillna("")
            if "review_progress" in identity_frame.columns
            else pd.Series("", index=identity_frame.index)
        )
        piles = (
            (LOT_PROGRESS_ALL, "all-lots", "All lots", int(len(identity_frame))),
            (
                PROGRESS_NOT_DONE,
                "not-done",
                "Not done",
                int(progress.eq(PROGRESS_NOT_DONE).sum()),
            ),
            (
                PROGRESS_PROCESSED,
                "processed",
                "Processed",
                int(progress.isin([PROGRESS_PROCESSED, PROGRESS_TOUCHED]).sum()),
            ),
        )
    view_slug = re.sub(r"[^a-z0-9]+", "-", view_label.casefold()).strip("-")
    columns = st.columns(len(piles))
    for column, (value, slug, label, count) in zip(columns, piles, strict=True):
        with column:
            if view_label == MEDIA_GROUP_LOTS:
                selected = st.session_state.get(
                    "collector_filter_lot_progress",
                    LOT_PROGRESS_ALL,
                ) or LOT_PROGRESS_ALL
            showing = selected == value
            suffix = "-on" if showing else ""
            st.button(
                (
                    f"**{format_count(count)}**  \n{label}  \nIn the table"
                    if showing
                    else f"**{format_count(count)}**  \n{label}"
                ),
                key=f"identity-pile-{slug}-{view_slug}{suffix}",
                width="stretch",
                help="Filter the listings table to these rows.",
                disabled=showing,
                on_click=(
                    _open_lot_progress
                    if view_label == MEDIA_GROUP_LOTS
                    else _open_identity_pile
                ),
                args=(value,),
            )
    if view_label == MEDIA_GROUP_LOTS:
        if selected == LOT_PROGRESS_ALL:
            st.caption(
                "Not done is still missing a media type, a piece count, "
                "a condition, or a verdict. "
                "A pile whose title states the count starts at VG+ and Reference only. "
                "✓ means those four are filled."
            )
        else:
            st.caption(
                f"Listings table is showing {selected.lower()}. "
                "Click All lots to clear it."
            )
        return
    pile_labels = {
        IDENTITY_QUEUE_ALL: "all listings in this view",
        "Filled": "matched",
        "Needs review": "need a decision",
        "Unmatched": "unmatched",
        "Lot": "lots",
    }
    if selected == IDENTITY_QUEUE_ALL:
        st.caption(
            identity_mix_caption(
                filled,
                review,
                unmatched,
                lots=(
                    lots
                    if view_label in {MEDIA_GROUP_ALL_MUSIC, MEDIA_GROUP_LOTS}
                    else 0
                ),
            )
        )
    else:
        st.caption(
            "Listings table is showing "
            f"{pile_labels.get(selected, selected.lower())}. "
            "Click All in this view to clear it."
        )


def _source_count_caption(dataframe: pd.DataFrame) -> str:
    counts = _source_count_frame(dataframe)
    parts = [
        f"{row.Marketplace} {format_count(int(row.Sales))}"
        for row in counts.itertuples(index=False)
        if int(row.Sales)
    ]
    return " · ".join(parts)


def _render_identity_reflection(
    identity_frame: pd.DataFrame,
    *,
    view_label: str,
    lot_count: int = 0,
) -> None:
    """Clickable identity piles, not a chart to decode."""
    _render_identity_queue_cards(
        identity_frame,
        view_label=view_label,
        lot_count=lot_count,
    )


# Per-type charts follow this order. "Bulk lot" is a pile with no
# LP, CD, cassette, EP, magazine, or mixed format in the title.
_LOT_CHART_TYPES = (
    "CD",
    "Cassette",
    "LP",
    "EP",
    "Mixed",
    "Bulk lot",
    "Magazine",
)


def _usd_to_jpy() -> float | None:
    """One USD→JPY reference rate for placing a foreign sale on the yen axis.

    The hover still shows the sale's own currency. A missing rate leaves
    those sales off the chart rather than inventing a conversion.
    """
    cached = st.session_state.get("_lot_chart_usd_jpy")
    if isinstance(cached, (int, float)) and float(cached) > 0:
        return float(cached)
    try:
        rate = float(latest_rate("USD", "JPY").rate)
    except (OSError, RuntimeError, ValueError):
        return None
    if rate <= 0:
        return None
    st.session_state["_lot_chart_usd_jpy"] = rate
    return rate


def _remember_chart_point(event: Any, memory_key: str) -> None:
    """Open the sale behind a clicked point, once per click."""
    identity = chart_point_identity(getattr(event, "selection", None))
    if not identity:
        return
    if st.session_state.get(memory_key) == identity:
        return
    st.session_state[memory_key] = identity
    _set_listing_identity(identity, synchronize_jump=True)


def _lot_scatter(
    group: pd.DataFrame,
    *,
    domain_top: int,
    color_by_type: bool,
    height: int,
    key: str,
) -> Any:
    """Pieces across, yen up. A click opens that sale."""
    pick = alt.selection_point(
        name="lot_point",
        fields=["Identity"],
        empty=False,
        nearest=True,
    )
    encoding: dict[str, Any] = {
        "x": alt.X(
            "Pieces:Q",
            scale=alt.Scale(domain=[0, domain_top]),
            title="Pieces in the lot",
        ),
        "y": alt.Y("Yen:Q", title="Sold price (JPY)"),
        "tooltip": [
            "Title:N",
            "Marketplace:N",
            "Lot type:N",
            alt.Tooltip("Pieces:Q", format=","),
            alt.Tooltip("Sold:N", title="Sold"),
            alt.Tooltip("Yen:Q", format=",.0f", title="Yen"),
            alt.Tooltip("USD:N", title="USD"),
            alt.Tooltip("Yen per piece:Q", format=",.0f", title="Yen per piece"),
        ],
    }
    if color_by_type:
        encoding["color"] = alt.Color("Lot type:N", title="Lot type")
    chart = (
        alt.Chart(group)
        .mark_circle(size=90, opacity=0.85)
        .encode(**encoding)
        .add_params(pick)
        .properties(height=height)
    )
    return st.altair_chart(
        chart,
        use_container_width=True,
        on_select="rerun",
        key=key,
    )


def _piece_axis_top(pieces: pd.Series, *, shared: bool) -> int:
    """Shared charts keep the 2,000-piece scale when a pile is that large.

    A type chart fits its own piles, so twenty cassettes are not drawn
    on the same axis as 1,600 CDs.
    """
    observed = int(pieces.max()) if len(pieces) else 0
    if shared and observed >= 200:
        return max(2000, observed)
    return max(int(observed * 1.15), observed + 1, 1)


def _render_lot_size_chart(sales: pd.DataFrame) -> None:
    """Two charts: every lot type, then the type the pills have open.

    Both axes are yen. Hover shows the price in the sale's currency
    and in USD when that amount is already stored.
    """
    points = lot_sale_points(sales, usd_to_jpy=_usd_to_jpy())
    st.caption(
        "Two charts. The first is every lot type. "
        "The switch opens one type. "
        "The axis is yen. Hover a point for the sale's own currency. "
        "Click a point to open that sale, including its notes."
    )
    if points.empty:
        st.caption(
            "A lot appears here once it has a piece count and a sold price."
        )
        return
    missing = max(len(sales) - len(points), 0)
    if missing:
        st.caption(
            f"{format_count(missing)} lots on this chip have no count or no sold price, "
            "so they are not on the chart."
        )
    st.markdown("**All lot types**")
    all_event = _lot_scatter(
        points,
        domain_top=_piece_axis_top(points["Pieces"], shared=True),
        color_by_type=True,
        height=280,
        key="lot_chart_all",
    )
    present = [
        name
        for name in _LOT_CHART_TYPES
        if name in set(points["Lot type"])
    ]
    for name in points["Lot type"].drop_duplicates():
        if name not in present:
            present.append(str(name))
    if not present:
        _remember_chart_point(all_event, "lot_chart_all_identity")
        return
    chart_key = "collector_lot_chart_type"
    if st.session_state.get(chart_key) not in present:
        st.session_state[chart_key] = present[0]
    chosen = st.pills(
        "One lot type",
        present,
        key=chart_key,
        label_visibility="collapsed",
    ) or present[0]
    subset = points.loc[points["Lot type"].eq(chosen)]
    if subset.empty:
        _remember_chart_point(all_event, "lot_chart_all_identity")
        return
    type_event = _lot_scatter(
        subset,
        domain_top=_piece_axis_top(subset["Pieces"], shared=False),
        color_by_type=False,
        height=240,
        key=f"lot_chart_{chosen}",
    )
    _remember_chart_point(all_event, "lot_chart_all_identity")
    _remember_chart_point(type_event, "lot_chart_type_identity")
    opened = _current_listing_identity()
    if opened:
        match = points.loc[points["Identity"].eq(opened)]
        if not match.empty:
            sale = match.iloc[0]
            st.caption(
                f"Opened {sale['Title']}. "
                f"{sale['Marketplace']} · {sale['Lot type']} · "
                f"{int(sale['Pieces'])} pieces · {sale['Sold']}. "
                "Notes and the rest of the record are under the listings table."
            )


def _render_sale_history_chart(
    sales: pd.DataFrame,
    history: pd.DataFrame,
    *,
    view_label: str,
) -> None:
    """Show sales beside 0-bid auctions for each format in this view."""
    chart = auction_outcome_chart(sales, history)
    if chart.empty:
        return
    held = int(chart["0-bid auctions"].sum()) if "0-bid auctions" in chart.columns else 0
    st.caption(
        f"{view_label}: a recorded 0 bids is not a sale. "
        f"Relists of a pressing that sold sit on that sale. "
        f"{format_count(held)} unsold offers are on the History tab."
    )
    st.bar_chart(
        chart,
        x="Format",
        y=["Sales", "0-bid auctions"],
        height=220,
    )


def _render_all_music_charts(
    identity_frame: pd.DataFrame,
    *,
    lot_count: int = 0,
    history: pd.DataFrame | None = None,
) -> None:
    """Marketplace counts already sit in the unique-sale cards."""
    _render_identity_reflection(
        identity_frame,
        view_label="All music",
        lot_count=lot_count,
    )
    _render_sale_history_chart(
        identity_frame,
        history if history is not None else pd.DataFrame(),
        view_label="All music",
    )


def _render_media_view_charts(
    filtered: pd.DataFrame,
    identity_frame: pd.DataFrame,
    *,
    view_label: str,
    lot_count: int = 0,
    history: pd.DataFrame | None = None,
) -> None:
    del filtered
    _render_identity_reflection(
        identity_frame,
        view_label=view_label,
        lot_count=lot_count,
    )
    if view_label == MEDIA_GROUP_LOTS:
        _render_lot_size_chart(identity_frame)
        return
    _render_sale_history_chart(
        identity_frame,
        history if history is not None else pd.DataFrame(),
        view_label=view_label,
    )


def render_dataset_overview(
    dataset: pd.DataFrame,
    filtered: pd.DataFrame,
    *,
    media_group: str,
    queue: pd.DataFrame | None = None,
    history: pd.DataFrame | None = None,
) -> None:
    """Show dataset-wide unique sales only on All music; otherwise the chip view."""
    identity_frame = queue if queue is not None else filtered
    parked_lots = 0
    if "job_lot" in dataset.columns:
        parked_lots = int(dataset["job_lot"].fillna(False).astype(bool).sum())
    if media_group == MEDIA_GROUP_ALL_MUSIC:
        source_counts = _source_count_frame(dataset)
        counts = {
            label: int(
                source_counts.loc[
                    source_counts["Marketplace"] == label, "Sales"
                ].sum()
            )
            for label in SOURCE_ORDER
        }
        unique_sales = sum(counts.values())
        metric_columns = st.columns(len(SOURCE_ORDER) + 1)
        metric_columns[0].metric(
            "Unique sales",
            format_count(unique_sales),
            help=" + ".join(
                f"{format_count(counts[label])} {label}"
                for label in SOURCE_ORDER
            ),
        )
        helps = {
            "Yahoo Auctions": "Public Yahoo Auctions closedsearch comps",
            "Yahoo フリマ": "Public Yahoo フリマ sold comps",
            "eBay": None,
            "Gripsweat": "Archive rows that are not already on eBay",
            "Buyee": "Legacy proxy rows not overlapped by Yahoo Auctions",
        }
        for index, label in enumerate(SOURCE_ORDER, start=1):
            count = counts[label]
            help_text = helps.get(label)
            if unique_sales and label in {"Yahoo Auctions", "Yahoo フリマ", "Buyee", "eBay"}:
                help_text = (
                    f"{count * 100 // unique_sales}%"
                    if help_text is None
                    else f"{help_text} ({count * 100 // unique_sales}%)"
                )
            metric_columns[index].metric(
                label,
                format_count(count),
                help=help_text,
            )
        st.caption(
            f"{format_count(unique_sales)} unique sales = "
            + " + ".join(
                f"{format_count(counts[label])} {label}"
                for label in SOURCE_ORDER
            )
            + ". Buyee / フリマ twins of Yahoo auction ids are hidden."
        )
        if parked_lots:
            st.caption(
                f"{format_count(parked_lots)} bulk lots sit on the Lots chip — "
                "click Lots to open them."
            )
        _render_all_music_charts(
            identity_frame,
            lot_count=parked_lots,
            history=history,
        )
        return

    _render_media_view_charts(
        filtered,
        identity_frame,
        view_label=media_group or "This view",
        lot_count=parked_lots if media_group == MEDIA_GROUP_LOTS else 0,
        history=history,
    )


def render_metrics(
    dataframe: pd.DataFrame,
    page_number: int,
    page_count: int,
    *,
    parked_lots: int = 0,
    queue: pd.DataFrame | None = None,
) -> None:
    """Render result-set metrics."""
    metrics = st.columns(6)

    metrics[0].metric(
        "This view",
        format_count(len(dataframe)),
    )

    metrics[1].metric(
        "On this page",
        format_count(
            min(
                len(dataframe),
                int(
                    st.session_state.get(
                        "_page_size",
                        250,
                    )
                ),
            )
        ),
    )

    metrics[2].metric(
        "Page",
        f"{page_number} / {page_count}",
    )

    metrics[3].metric(
        "Sellers",
        format_count(
            dataframe["seller"]
            .replace("", pd.NA)
            .nunique()
        ),
    )

    metrics[4].metric(
        "In collection",
        format_count(
            int(
                dataframe[
                    "in_collection_display"
                ].sum()
            )
        ),
    )

    metrics[5].metric(
        "Pressing groups",
        format_count(
            dataframe[
                "pressing_group_key"
            ]
            .replace("", pd.NA)
            .nunique()
        ),
    )

    identity_counts = (
        (queue if queue is not None else dataframe)
        .get(
            "identity_status_display",
            pd.Series(dtype="object"),
        )
        .fillna("Unmatched")
        .value_counts()
    )
    filled = int(identity_counts.get("Filled", 0))
    needs_review = int(identity_counts.get("Needs review", 0))
    unmatched = int(identity_counts.get("Unmatched", 0))
    lots = int(identity_counts.get("Lot", 0))
    overlap_counts = (
        dataframe.get(
            "overlap_display",
            pd.Series(dtype="object"),
        )
        .fillna("")
        .value_counts()
    )
    shared = int(overlap_counts.get("Shared pressing", 0))
    same_listing = int(overlap_counts.get("Same listing", 0))
    extra_bits = []
    if shared:
        extra_bits.append(f"{format_count(shared)} shared pressings")
    if same_listing:
        extra_bits.append(f"{format_count(same_listing)} same listing")
    extra = f" · {' · '.join(extra_bits)}" if extra_bits else ""
    selected_queue = st.session_state.get(
        FILTER_WIDGET_KEYS["identity"],
        IDENTITY_QUEUE_ALL,
    ) or IDENTITY_QUEUE_ALL
    if selected_queue != IDENTITY_QUEUE_ALL:
        queue_label = {
            "Filled": "matched",
            "Needs review": "need a decision",
            "Unmatched": "unmatched",
            "Lot": "lots",
        }.get(selected_queue, selected_queue.lower())
        st.caption(
            f"Listings table: {queue_label} · "
            f"{format_count(len(dataframe))} rows. "
            "Change the pile with the cards above."
        )
    st.caption(
        identity_mix_caption(
            filled,
            needs_review,
            unmatched,
            lots,
        )
        + extra
    )



def render_listing_table(
    dataframe: pd.DataFrame,
    *,
    key: str,
    show_changed: bool = False,
) -> None:
    """Render a hoverable click-to-review listing grid."""
    duration = pd.to_numeric(
        dataframe.get(
            "auction_duration_days",
            pd.Series(
                pd.NA,
                index=dataframe.index,
            ),
        ),
        errors="coerce",
    ).map(
        lambda value: (
            "—"
            if pd.isna(value)
            else f"{float(value):.2f}"
        )
    )

    identities = _listing_identity_series(
        dataframe
    ).astype(str)

    selected_identity = (
        _current_listing_identity()
    )

    display = pd.DataFrame(
        {
            "__identity":
                identities,
            "__current_listing":
                identities.eq(
                    selected_identity
                ),
            "Marketplace":
                dataframe["marketplace"],
            "Listing ID":
                dataframe["listing_id"],
            "Title":
                dataframe["title"],
            "Copy":
                dataframe["copy_status"]
                if "copy_status" in dataframe.columns
                else "",
            "Seller":
                dataframe["seller"],
            "Sale type":
                dataframe["sale_type_display"],
            "Opened":
                dataframe[
                    "opening_display"
                ].map(format_datetime),
            "Closed":
                dataframe[
                    "closing_display"
                ].map(format_datetime),
            "Added":
                dataframe[
                    "_audit_first_seen_at"
                ].map(format_datetime),
            "Activity":
                dataframe[
                    "_activity_display"
                ].map(format_datetime),
            "Date basis":
                dataframe[
                    "_activity_date_basis"
                ],
            "Duration days":
                duration,
            "Starting bid":
                [
                    format_money(
                        value,
                        currency,
                    )
                    for value, currency in zip(
                        dataframe[
                            "starting_local"
                        ],
                        dataframe[
                            "currency_display"
                        ],
                    )
                ],
            "Hammer before tax":
                [
                    format_money(
                        value,
                        currency,
                    )
                    for value, currency in zip(
                        dataframe[
                            "hammer_local"
                        ],
                        dataframe[
                            "currency_display"
                        ],
                    )
                ],
            "Tax":
                [
                    format_money(
                        value,
                        currency,
                    )
                    for value, currency in zip(
                        dataframe[
                            "tax_local"
                        ],
                        dataframe[
                            "currency_display"
                        ],
                    )
                ],
            "Total with tax":
                [
                    format_money(
                        value,
                        currency,
                    )
                    for value, currency in zip(
                        dataframe[
                            "total_local"
                        ],
                        dataframe[
                            "currency_display"
                        ],
                    )
                ],
            "Total USD":
                dataframe[
                    "total_usd"
                ].map(format_usd),
            "Buyout":
                [
                    format_money(
                        value,
                        currency,
                    )
                    for value, currency in zip(
                        dataframe[
                            "buyout_local"
                        ],
                        dataframe[
                            "currency_display"
                        ],
                    )
                ],
            "Bids":
                [
                    None
                    if pd.isna(value)
                    else int(value)
                    for value in dataframe[
                        "bid_count_display"
                    ]
                ],
            "Cycles":
                dataframe["listing_cycles"]
                if "listing_cycles" in dataframe.columns
                else pd.Series(pd.NA, index=dataframe.index, dtype="Int64"),
            "Days to sell":
                dataframe["days_to_sell"]
                if "days_to_sell" in dataframe.columns
                else pd.Series(pd.NA, index=dataframe.index, dtype="Int64"),
            "Identity":
                dataframe[
                    "identity_status_display"
                ],
            "Overlap":
                dataframe.get(
                    "overlap_display",
                    pd.Series("", index=dataframe.index),
                ),
            "Recent":
                dataframe.get(
                    "recent_change_display",
                    pd.Series("", index=dataframe.index),
                ),
            "Recent detail":
                dataframe.get(
                    "recent_change_detail",
                    pd.Series("", index=dataframe.index),
                ),
            "Updated":
                dataframe[
                    "identity_updated_display"
                ],
            "Label":
                dataframe[
                    "label_display"
                ],
            "Year":
                dataframe[
                    "release_year_display"
                ],
            "Listing photo":
                dataframe[
                    "listing_image_url"
                ],
            "Discogs":
                dataframe[
                    "discogs_thumb_url"
                ],
            "Matrix / catalog":
                dataframe[
                    "catalog_display"
                ],
            "Pressing key":
                dataframe[
                    "pressing_token"
                ],
            "In collection":
                dataframe[
                    "in_collection_display"
                ].map(
                    {
                        True: "Yes",
                        False: "No",
                    }
                ),
            "Verdict":
                dataframe[
                    "verdict_display"
                ],
            "Detail status":
                dataframe[
                    "detail_status_display"
                ],
            "Listing":
                dataframe[
                    "auction_url"
                ],
        }
    )

    link_renderer = JsCode(
        """
        class ListingLinkRenderer {
            init(params) {
                this.eGui = document.createElement("a");

                const url = params.value || "";

                if (!url) {
                    this.eGui.textContent = "";
                    return;
                }

                this.eGui.textContent = "Open ↗";
                this.eGui.href = url;
                this.eGui.target = "_blank";
                this.eGui.rel = "noopener noreferrer";
                this.eGui.className = "collector-listing-link";

                this.eGui.addEventListener(
                    "click",
                    (event) => event.stopPropagation()
                );
            }

            getGui() {
                return this.eGui;
            }
        }
        """
    )

    thumb_renderer = JsCode(
        """
        class IdentityThumbRenderer {
            init(params) {
                this.eGui = document.createElement("div");
                const url = params.value || "";
                if (!url) {
                    return;
                }
                const image = document.createElement("img");
                image.src = url;
                image.alt = "";
                image.style.height = "44px";
                image.style.width = "44px";
                image.style.objectFit = "cover";
                image.style.borderRadius = "4px";
                image.style.pointerEvents = "none";
                this.eGui.appendChild(image);
            }
            getGui() {
                return this.eGui;
            }
        }
        """
    )

    selected_row_rule = JsCode(
        """
        function(params) {
            return Boolean(
                params.data
                && params.data.__current_listing
            );
        }
        """
    )

    row_identity = JsCode(
        """
        function(params) {
            return params.data.__identity;
        }
        """
    )

    keep_current_row = JsCode(
        """
        function(params) {
            const api = params.api;
            if (!api || !api.forEachNode) {
                return;
            }
            let index = -1;
            api.forEachNode(function(node) {
                if (index < 0 && node.data && node.data.__current_listing) {
                    index = node.rowIndex;
                }
            });
            if (index < 0) {
                return;
            }
            const first = typeof api.getFirstDisplayedRowIndex === "function"
                ? api.getFirstDisplayedRowIndex()
                : 0;
            const last = typeof api.getLastDisplayedRowIndex === "function"
                ? api.getLastDisplayedRowIndex()
                : first;
            if (index >= first && index <= last) {
                return;
            }
            if (first > 0) {
                return;
            }
            api.ensureIndexVisible(index, "middle");
        }
        """
    )

    grid_options = {
        "columnDefs": [
            {
                "field": "__identity",
                "hide": True,
            },
            {
                "field": "__current_listing",
                "hide": True,
            },
            {
                "field": "Listing photo",
                "headerName": "Photo",
                "pinned": "left",
                "lockPinned": True,
                "width": 68,
                "minWidth": 68,
                "maxWidth": 76,
                "sortable": False,
                "cellRenderer": thumb_renderer,
            },
            {
                "field": "Discogs",
                "headerName": "Discogs",
                "pinned": "left",
                "lockPinned": True,
                "width": 76,
                "minWidth": 76,
                "maxWidth": 84,
                "sortable": False,
                "cellRenderer": thumb_renderer,
            },
            {
                "field": "Recent",
                "headerName": "Status",
                "pinned": "left",
                "lockPinned": True,
                "width": 64,
                "minWidth": 58,
                "maxWidth": 76,
                "sortable": True,
                "tooltipField": "Recent detail",
                "headerTooltip": (
                    "On a bulk lot, blank means media type, piece count, "
                    "condition, or verdict is still empty. "
                    "✓ means those four are filled."
                ),
                "cellStyle": {
                    "textAlign": "center",
                    "fontWeight": "700",
                },
            },
            {
                "field": "Recent detail",
                "headerName": "Changed",
                "hide": not show_changed,
                "pinned": "left" if show_changed else None,
                "width": 168,
                "minWidth": 140,
            },
            {
                "field": "Marketplace",
                "pinned": "left",
                "lockPinned": True,
                "width": 118,
                "minWidth": 105,
            },
            {
                "field": "Listing ID",
                "pinned": "left",
                "lockPinned": True,
                "width": 170,
                "minWidth": 145,
            },
            {
                "field": "Title",
                "pinned": "left",
                "lockPinned": True,
                "width": 480,
                "minWidth": 330,
                "tooltipField": "Title",
            },
            {
                "field": "Seller",
                "width": 190,
                "minWidth": 150,
                "tooltipField": "Seller",
            },
            {
                "field": "Sale type",
                "width": 145,
            },
            {
                "field": "Opened",
                "width": 155,
            },
            {
                "field": "Closed",
                "width": 155,
            },
            {
                "field": "Added",
                "width": 155,
            },
            {
                "field": "Activity",
                "width": 155,
            },
            {
                "field": "Date basis",
                "width": 120,
            },
            {
                "field": "Duration days",
                "width": 125,
            },
            {
                "field": "Starting bid",
                "width": 125,
            },
            {
                "field": "Hammer before tax",
                "width": 155,
            },
            {
                "field": "Tax",
                "width": 105,
            },
            {
                "field": "Total with tax",
                "width": 145,
            },
            {
                "field": "Total USD",
                "width": 120,
            },
            {
                "field": "Buyout",
                "width": 115,
            },
            {
                "field": "Bids",
                "width": 82,
            },
            {
                "field": "Cycles",
                "width": 90,
                "headerTooltip": "How many times this pressing was offered as an auction, including listings with 0 bids",
            },
            {
                "field": "Days to sell",
                "width": 120,
                "headerTooltip": "Days from the first no-bid auction of this pressing to this sale",
            },
            {
                "field": "Identity",
                "width": 128,
            },
            {
                "field": "Updated",
                "width": 100,
            },
            {
                "field": "Label",
                "width": 140,
                "tooltipField": "Label",
            },
            {
                "field": "Year",
                "width": 80,
            },
            {
                "field": "Matrix / catalog",
                "width": 155,
                "tooltipField":
                    "Matrix / catalog",
            },
            {
                "field": "Pressing key",
                "width": 155,
                "tooltipField":
                    "Pressing key",
            },
            {
                "field": "In collection",
                "width": 125,
            },
            {
                "field": "Verdict",
                "width": 155,
            },
            {
                "field": "Detail status",
                "width": 125,
            },
            {
                "field": "Listing",
                "width": 105,
                "sortable": False,
                "cellRenderer":
                    link_renderer,
            },
        ],
        "defaultColDef": {
            "sortable": True,
            "resizable": True,
            "filter": False,
            "editable": False,
            "wrapHeaderText": True,
            "autoHeaderHeight": True,
        },
        "rowSelection": {
            "mode": "singleRow",
            "checkboxes": False,
            "headerCheckbox": False,
            "enableClickSelection": True,
        },
        "cellSelection": False,
        "suppressRowHoverHighlight": False,
        "suppressCellFocus": True,
        "animateRows": False,
        "ensureDomOrder": True,
        "rowHeight": 52,
        "headerHeight": 44,
        "tooltipShowDelay": 150,
        "getRowId": row_identity,
        "suppressScrollOnNewData": True,
        "onFirstDataRendered": keep_current_row,
        "onRowDataUpdated": keep_current_row,
        "rowClassRules": {
            "collector-current-row":
                selected_row_rule,
        },
    }

    custom_css = {
        ".ag-row": {
            "cursor":
                "pointer !important",
        },
        ".ag-row-hover": {
            "background-color":
                "rgba(37, 99, 235, 0.08) !important",
        },
        ".ag-row-selected": {
            "background-color":
                "rgba(37, 99, 235, 0.14) !important",
            "box-shadow":
                "inset 4px 0 0 rgb(37, 99, 235) !important",
        },
        ".collector-current-row": {
            "background-color":
                "rgba(37, 99, 235, 0.14) !important",
            "box-shadow":
                "inset 4px 0 0 rgb(37, 99, 235) !important",
        },
        ".ag-selection-checkbox": {
            "display":
                "none !important",
        },
        ".ag-header-select-all": {
            "display":
                "none !important",
        },
        ".ag-cell": {
            "display":
                "flex",
            "align-items":
                "center",
        },
        ".collector-listing-link": {
            "color":
                "rgb(37, 99, 235) !important",
            "font-weight":
                "600",
            "text-decoration":
                "none",
        },
        ".collector-listing-link:hover": {
            "text-decoration":
                "underline",
        },
    }

    st.caption(
        "Hover over a row to inspect it. Click anywhere on the row to open its details."
    )

    # selectionChanged still fires when server_wins replaces row data.
    # That follow-up has no selected row and was replacing the click
    # before Streamlit could read it. Only a real click may return.
    click_returns_value = JsCode(
        """
        function({streamlitRerunEventTriggerName, eventData}) {
            if (streamlitRerunEventTriggerName === "rowClicked") {
                return true;
            }
            if (streamlitRerunEventTriggerName !== "selectionChanged") {
                return false;
            }
            const source = eventData && eventData.source;
            if (source === "rowDataChanged" || source === "api") {
                return false;
            }
            const api = eventData && eventData.api;
            if (api && api.getSelectedNodes) {
                return api.getSelectedNodes().length > 0;
            }
            return false;
        }
        """
    )

    response = AgGrid(
        display,
        gridOptions=grid_options,
        height=560,
        theme="streamlit",
        update_on=[
            "selectionChanged",
            "rowClicked",
        ],
        should_grid_return=click_returns_value,
        allow_unsafe_jscode=True,
        enable_enterprise_modules=False,
        show_toolbar=False,
        server_sync_strategy="server_wins",
        custom_css=custom_css,
        key=key,
    )

    identity = _grid_click_identity(
        response
    )

    if (
        not identity
        or identity
        == selected_identity
    ):
        return

    valid_identities = set(
        identities.tolist()
    )

    if identity not in valid_identities:
        return

    _set_listing_identity(
        identity,
        synchronize_jump=True,
    )

    _listing_workspace_rerun()



def _listing_workspace_rerun() -> None:
    """Rerun the listings fragment when present; otherwise the full app."""
    scope = st.session_state.get(
        "_listing_table_rerun_scope",
        "app",
    )
    if scope == "fragment":
        st.rerun(scope="fragment")
    else:
        st.rerun()


def render_pagination(
    page_number: int,
    page_count: int,
    key_prefix: str = "pagination",
) -> None:
    """Render page navigation controls with a unique namespace."""
    columns = st.columns(
        [
            2,
            *([1] * min(page_count, 7)),
            2,
        ]
    )

    with columns[0]:
        if st.button(
            "← Previous",
            disabled=page_number <= 1,
            width="stretch",
            key=f"{key_prefix}:previous",
        ):
            st.session_state[
                "_listing_page"
            ] = page_number - 1
            _listing_workspace_rerun()

    visible_pages = list(
        range(
            1,
            min(page_count, 7) + 1,
        )
    )

    for position, candidate in enumerate(
        visible_pages,
        start=1,
    ):
        with columns[position]:
            label = (
                f"• {candidate} •"
                if candidate == page_number
                else str(candidate)
            )

            if st.button(
                label,
                key=(
                    f"{key_prefix}:"
                    f"page:{candidate}"
                ),
                width="stretch",
            ):
                st.session_state[
                    "_listing_page"
                ] = candidate
                _listing_workspace_rerun()

    with columns[-1]:
        if st.button(
            "Next →",
            disabled=page_number >= page_count,
            width="stretch",
            key=f"{key_prefix}:next",
        ):
            st.session_state[
                "_listing_page"
            ] = page_number + 1
            _listing_workspace_rerun()



def _shortlist_needs_cover(shortlist: list[dict[str, Any]]) -> bool:
    for hit in shortlist:
        if not isinstance(hit, dict) or not hit.get("id"):
            continue
        labels = hit.get("label") or []
        if isinstance(labels, str):
            labels = [labels]
        has_label = any(str(item).strip() for item in labels)
        if not str(hit.get("thumb") or "").strip() or not has_label:
            return True
    return False


def _cover_fields(payload: dict[str, Any]) -> dict[str, Any]:
    draft = map_release_payload(payload)
    names: list[str] = []
    for choice in draft.labels:
        name = (choice.display_name or "").strip()
        if name and name not in names:
            names.append(name)
    if not names and (draft.label_name or "").strip():
        names.append(draft.label_name.strip())
    return {"thumb": draft.discogs_thumb_url or "", "label": names}


def _enrich_shortlist_covers(
    shortlist: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], bool]:
    """Fill missing Discogs covers and labels, one release lookup per id."""
    client = DiscogsClient(timeout=8.0)
    cache: dict[int, dict[str, Any]] = st.session_state.setdefault(
        "_discogs_cover_cache",
        {},
    )
    changed = False
    updated: list[dict[str, Any]] = []
    looked_up = 0
    for hit in shortlist:
        if not isinstance(hit, dict) or not _shortlist_needs_cover([hit]):
            updated.append(hit)
            continue
        if looked_up >= 3:
            updated.append(hit)
            continue
        looked_up += 1
        release_id = int(hit["id"])
        if release_id not in cache:
            try:
                cache[release_id] = _cover_fields(client.get_release(release_id))
            except DiscogsRateLimitError:
                raise
            except Exception:
                cache[release_id] = {}
        fields = cache[release_id]
        if not fields:
            updated.append(hit)
            continue
        card = dict(hit)
        if fields.get("thumb") and not str(card.get("thumb") or "").strip():
            card["thumb"] = fields["thumb"]
            changed = True
        if fields.get("label") and not card.get("label"):
            card["label"] = list(fields["label"])
            changed = True
        updated.append(card)
    return updated, changed


def _save_shortlist_covers(
    marketplace: str,
    listing_id: str,
    shortlist: list[dict[str, Any]],
) -> None:
    with get_engine().begin() as connection:
        connection.execute(
            text(
                """
                UPDATE warehouse.auction
                SET discogs_shortlist = CAST(:shortlist AS jsonb)
                WHERE marketplace = :marketplace
                  AND listing_id = :listing_id
                """
            ),
            {
                "marketplace": marketplace,
                "listing_id": listing_id,
                "shortlist": json.dumps(shortlist, ensure_ascii=False),
            },
        )


def load_identity_shortlist(
    marketplace: str,
    listing_id: str,
) -> list[dict[str, Any]]:
    """Load cached Discogs candidates for one warehouse sale."""
    with get_engine().connect() as connection:
        raw = connection.execute(
            text(
                """
                SELECT discogs_shortlist
                FROM warehouse.auction
                WHERE marketplace = :marketplace
                  AND listing_id = :listing_id
                """
            ),
            {
                "marketplace": marketplace,
                "listing_id": listing_id,
            },
        ).scalar()

    if raw is None:
        return []
    if isinstance(raw, str):
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, list) else []
    if isinstance(raw, list):
        return raw
    return []


def discogs_search_already_finished(marketplace: str, listing_id: str) -> bool:
    """True when this sale was already searched and the shortlist was stored."""
    with get_engine().connect() as connection:
        fetched = connection.execute(
            text(
                """
                SELECT discogs_shortlist_fetched_at IS NOT NULL
                FROM warehouse.auction
                WHERE marketplace = :marketplace
                  AND listing_id = :listing_id
                """
            ),
            {
                "marketplace": marketplace,
                "listing_id": listing_id,
            },
        ).scalar()
    return bool(fetched)


_CATALOG_JOBS: dict[str, str] = {}
_CATALOG_HITS: dict[str, list[dict[str, Any]]] = {}
_CATALOG_LOCK = threading.Lock()


def _catalog_job_state(identity: str) -> str | None:
    with _CATALOG_LOCK:
        return _CATALOG_JOBS.get(identity)


def _clear_catalog_job(identity: str) -> None:
    with _CATALOG_LOCK:
        _CATALOG_JOBS.pop(identity, None)


def _ensure_catalog_job(
    identity: str,
    *,
    artist: str | None,
    title: str | None,
    query: str,
    listing_media: str | None,
    listing_image: str | None = None,
) -> None:
    """Look up the catalog the user typed, off the page thread."""
    with _CATALOG_LOCK:
        if _CATALOG_JOBS.get(identity) == "running":
            return
        _CATALOG_JOBS[identity] = "running"

    def work() -> None:
        hits: list[dict[str, Any]] = []
        state = "done"
        try:
            hits = search_user_catalog(
                DiscogsClient(timeout=8.0),
                artist=artist,
                title=title,
                query=query,
                listing_media=listing_media,
            )
        except DiscogsRateLimitError:
            state = "rate_limit"
        except Exception:
            state = "failed"
        if state == "done" and listing_image and hits:
            try:
                hits = rank_catalog_covers(hits, listing_image)
            except Exception:
                pass
        with _CATALOG_LOCK:
            _CATALOG_HITS[identity] = hits
            _CATALOG_JOBS[identity] = state

    threading.Thread(
        target=work,
        name=f"discogs-catalog-{identity}",
        daemon=True,
    ).start()


@st.fragment(run_every="1s")
def _poll_catalog_search(identity: str) -> None:
    """Refresh once the typed catalog search returns."""
    state = _catalog_job_state(identity) or "running"
    if state == "running":
        st.caption("Searching the catalog…")
        return
    if _current_listing_identity() != identity:
        _clear_catalog_job(identity)
        return
    with _CATALOG_LOCK:
        hits = list(_CATALOG_HITS.pop(identity, []))
    st.session_state[f"_catalog_hits:{identity}"] = hits
    st.session_state[f"_catalog_state:{identity}"] = state
    _clear_catalog_job(identity)
    st.rerun(scope="app")


def _render_choice_cards(
    hits: list[dict[str, Any]],
    *,
    marketplace: str,
    listing_id: str,
    identity: str,
    listing_media: str,
    key_prefix: str,
) -> None:
    """One Discogs row with Use this. A format mismatch stays clickable."""
    listing_label = listing_format_label(listing_media)
    for index, hit in enumerate(hits):
        release_id = hit.get("id")
        title = hit.get("title") or f"Release {release_id}"
        catno = hit.get("catno") or ""
        country = hit.get("country") or ""
        year = hit.get("year") or ""
        thumb = hit.get("thumb") or ""
        formats = hit.get("format") or []
        if isinstance(formats, str):
            formats = [formats]
        format_label = discogs_format_label(
            [str(item) for item in formats if str(item).strip()]
        )
        compatible = listing_media_compatible(
            listing_media,
            " ".join(str(item) for item in formats),
        )
        bits = [f"**{format_label}**"] if format_label else []
        if catno:
            bits.append(f"`{catno}`")
        if country:
            bits.append(str(country))
        if year:
            bits.append(str(year))
        else:
            bits.append("release date missing on Discogs")
        labels = hit.get("label") or []
        if isinstance(labels, str):
            labels = [labels]
        label_names: list[str] = []
        for label in labels:
            label_text = str(label).strip()
            if label_text and label_text not in label_names:
                label_names.append(label_text)
        columns = st.columns([1, 4, 1])
        with columns[0]:
            if thumb:
                st.image(thumb, width=96)
            else:
                st.caption("No cover")
        with columns[1]:
            st.markdown(f"**{title}**")
            if bits:
                st.caption(" · ".join(bits))
            if label_names:
                st.markdown(f"Label: {label_names[0]}")
            if listing_label and format_label and not compatible:
                st.caption(
                    f"Different format than this listing ({listing_label})."
                )
        with columns[2]:
            # if-button (not on_click): commit + fragment rerun must run in
            # this editor fragment so merge_discogs_fill_into_row sees the fill.
            if st.button(
                "Use this",
                key=f"{key_prefix}:{identity}:{release_id}:{index}",
            ):
                _commit_discogs_choice(
                    marketplace,
                    listing_id,
                    int(release_id),
                    identity,
                    {
                        "catno": catno,
                        "country": country,
                        "year": year,
                        "thumb": thumb,
                        "title": title,
                        "format": formats,
                        "label_names": label_names,
                    },
                )


@st.fragment
def _shelf_format(hit: dict[str, Any]) -> str:
    """Format chip for the cover shelf. SACD stays its own pile."""
    formats = hit.get("format") or []
    if isinstance(formats, str):
        formats = [formats]
    blob = " ".join(str(item) for item in formats)
    if re.search(r"\bsacd\b|super\s+audio", blob, re.IGNORECASE):
        return "SACD"
    return discogs_format_label(
        [str(item) for item in formats if str(item).strip()]
    ) or "Other"


def _render_cover_grid(
    hits: list[dict[str, Any]],
    *,
    marketplace: str,
    listing_id: str,
    identity: str,
    listing_media: str,
    key_prefix: str,
) -> None:
    """Covers in a row, with the catalog number under the picture."""
    listing_label = listing_format_label(listing_media)
    for start in range(0, len(hits), 4):
        columns = st.columns(4)
        for offset, hit in enumerate(hits[start : start + 4]):
            release_id = hit.get("id")
            catno = hit.get("catno") or ""
            country = hit.get("country") or ""
            year = hit.get("year") or ""
            thumb = hit.get("thumb") or ""
            format_label = _shelf_format(hit)
            with columns[offset]:
                if thumb:
                    st.image(thumb, width=140)
                else:
                    st.caption("No cover")
                st.markdown(f"**{catno or 'No catalog'}**")
                bits = [format_label]
                if country:
                    bits.append(str(country))
                if year:
                    bits.append(str(year))
                st.caption(" · ".join(bits))
                if listing_label and format_label and not listing_media_compatible(
                    listing_media,
                    " ".join(
                        str(item)
                        for item in (
                            hit.get("format")
                            if isinstance(hit.get("format"), list)
                            else [hit.get("format") or ""]
                        )
                    ),
                ):
                    st.caption(f"Different format ({listing_label}).")
                if st.button(
                    "Use this",
                    key=f"{key_prefix}:{identity}:{release_id}:{start + offset}",
                ):
                    _commit_discogs_choice(
                        marketplace,
                        listing_id,
                        int(release_id),
                        identity,
                        {
                            "catno": catno,
                            "country": country,
                            "year": year,
                            "thumb": thumb,
                            "title": hit.get("title") or "",
                            "format": hit.get("format") or [],
                            "label_names": hit.get("label") or [],
                        },
                    )


_CATALOG_PAGE_SIZE = 8


def _render_catalog_shelf(
    hits: list[dict[str, Any]],
    *,
    marketplace: str,
    listing_id: str,
    identity: str,
    listing_media: str,
    key_prefix: str,
) -> None:
    """Browse a large Discogs result by cover and format, not by catalog number."""
    labels: list[str] = []
    for hit in hits:
        label = _shelf_format(hit)
        if label not in labels:
            labels.append(label)
    listing_label = listing_format_label(listing_media)
    options = ["All", *labels] if labels else ["All"]
    format_key = f"catalog-format:{identity}"
    typed = st.session_state.get(f"_catalog_typed:{identity}")
    format_for = f"catalog-format-for:{identity}"
    if format_key not in st.session_state or st.session_state.get(format_for) != typed:
        st.session_state[format_for] = typed
        st.session_state[format_key] = (
            "All"
            if query_is_year(typed)
            else listing_label
            if listing_label in labels
            else "All"
        )
    if st.session_state.get(format_key) not in options:
        st.session_state[format_key] = "All"
    chosen = st.radio(
        "Format",
        options,
        horizontal=True,
        key=format_key,
    )
    visible = [hit for hit in hits if chosen == "All" or _shelf_format(hit) == chosen]
    close = [hit for hit in visible if hit.get("photo_same") is True]
    rest = [hit for hit in visible if hit not in close]
    compared = any("photo_distance" in hit for hit in hits)
    if compared:
        st.caption(
            "Same cover means the pixels and the colors agree. "
            "Another picture of the same catalog stays in the list. "
            "Closer colors are first. A spine or disc photo will not match a front cover."
        )
    else:
        st.caption("Browse by cover and format. The catalog number is under each picture.")
    grid_args = dict(
        marketplace=marketplace,
        listing_id=listing_id,
        identity=identity,
        listing_media=listing_media,
    )
    if close:
        st.markdown("**Same cover as the listing photo**")
        _render_cover_grid(close, key_prefix=f"{key_prefix}-close", **grid_args)
    if not rest:
        return
    page_key = f"catalog-page:{identity}:{chosen}"
    page = int(st.session_state.get(page_key, 0) or 0)
    page_count = max(1, (len(rest) + _CATALOG_PAGE_SIZE - 1) // _CATALOG_PAGE_SIZE)
    if page >= page_count:
        page = 0
    start = page * _CATALOG_PAGE_SIZE
    window = rest[start : start + _CATALOG_PAGE_SIZE]
    st.markdown(
        f"**Other releases** — {start + 1}–{start + len(window)} of {len(rest)}"
    )
    _render_cover_grid(window, key_prefix=f"{key_prefix}-page", **grid_args)
    if page_count == 1:
        return
    nav = st.columns(2)
    with nav[0]:
        if page > 0 and st.button("Previous covers", key=f"{key_prefix}-prev:{chosen}"):
            st.session_state[page_key] = page - 1
            st.rerun()
    with nav[1]:
        if page + 1 < page_count and st.button(
            "More covers",
            key=f"{key_prefix}-more:{chosen}",
        ):
            st.session_state[page_key] = page + 1
            st.rerun()


def _render_catalog_search(
    *,
    identity: str,
    artist: str | None,
    title: str | None,
    listing_media: str,
    listing_image: str | None = None,
) -> None:
    """Typed Discogs search when the guessed candidate is the wrong record."""
    st.markdown("**Look up on Discogs**")
    st.caption(
        "Type a year, an album name, or a catalog number. "
        "A year lists every release Discogs dates to that year for this artist, "
        "in every format, including compilations and appearances. "
        "A catalog number is searched across Discogs, including a soundtrack "
        "filed under another artist."
    )
    query = st.text_input(
        "Year, album, or catalog",
        key=f"catalog-query:{identity}",
        placeholder="1972, 女記者, or MR 3037",
        label_visibility="collapsed",
    )
    if st.button("Look up", key=f"catalog-go:{identity}"):
        typed = clean_text(query)
        if len(typed) < 2:
            st.session_state[f"_catalog_state:{identity}"] = "short"
        else:
            st.session_state.pop(f"_catalog_hits:{identity}", None)
            st.session_state[f"_catalog_state:{identity}"] = "running"
            st.session_state[f"_catalog_typed:{identity}"] = typed
            _ensure_catalog_job(
                identity,
                artist=artist,
                title=title,
                query=typed,
                listing_media=listing_media or None,
                listing_image=listing_image,
            )
    state = _catalog_job_state(identity) or st.session_state.get(
        f"_catalog_state:{identity}"
    )
    if state == "running" or _catalog_job_state(identity) == "running":
        _poll_catalog_search(identity)
        return
    if state == "short":
        st.caption("Type at least a catalog number or an album name.")
    elif state == "rate_limit":
        st.warning("Discogs rate limit — wait a minute, then search again.")
    elif state == "failed":
        st.warning("Discogs did not finish this search. Try the catalog again.")
    hits = st.session_state.get(f"_catalog_hits:{identity}") or []
    if state == "done" and not hits:
        st.caption(
            "Discogs has nothing under that year, album, or catalog."
        )


def _commit_discogs_choice(
    marketplace: str,
    listing_id: str,
    release_id: int,
    identity: str,
    preview: dict[str, Any] | None = None,
) -> None:
    """Persist Use this and fill the open form without rebuilding load_records.

    The shortlist card already has catalog / country / year / cover. Paint
    those into session immediately, write Discogs to the warehouse, then
    patch the table row. Clearing load_records here forced a multi-second
    rebuild and made Use this feel broken.
    """
    card = dict(preview or {})
    format_blob = " ".join(
        str(item)
        for item in (
            card.get("format")
            if isinstance(card.get("format"), list)
            else [card.get("format") or card.get("format_label") or ""]
        )
    )
    card_formats = (
        card.get("format")
        if isinstance(card.get("format"), list)
        else [card.get("format") or card.get("format_label") or ""]
    )
    optimistic_media = review_media_from_discogs(card_formats)
    optimistic = {
        "catalog_number": clean_text(card.get("catno") or card.get("catalog_number")),
        "country": clean_text(card.get("country")),
        "region": _region_from_discogs_country(card.get("country")),
        "release_year": card.get("year") or card.get("release_year"),
        "original_release_year": card.get("year") or card.get("release_year"),
        "discogs_thumb_url": clean_text(card.get("thumb") or card.get("discogs_thumb_url")),
        "label_names": card.get("label_names") or card.get("label"),
        "format": [str(item) for item in card_formats if str(item).strip()],
        "format_detail": format_blob or None,
        "media_type": optimistic_media,
        "title": clean_text(card.get("title")),
        "display_title": clean_text(card.get("title")),
        "generation": (
            "PROMO"
            if re.search(
                r"\bpromo\b|promotional|見本",
                format_blob,
                re.IGNORECASE,
            )
            else (
                "REISSUE"
                if re.search(r"\bre-?issue\b|repress|再発|復刻", format_blob, re.IGNORECASE)
                else "UNKNOWN"
            )
        ),
        "identity_status": "filled_manual",
    }
    st.session_state[_discogs_fill_key(identity)] = {
        key: value for key, value in optimistic.items() if value not in (None, "", [])
    }
    # Keep grades already typed on the form. Do not bump editor revision.
    st.session_state[f"_keep_open:{identity}"] = True

    result = apply_release_choice(
        get_engine(),
        marketplace=marketplace,
        listing_id=listing_id,
        release_id=int(release_id),
    )
    merged = {
        **st.session_state.get(_discogs_fill_key(identity), {}),
        **{
            key: value
            for key, value in result.items()
            if value not in (None, "", ())
        },
        "identity_status": "filled_manual",
    }
    if result.get("region"):
        merged["region"] = result["region"]
    elif result.get("country"):
        merged["region"] = _region_from_discogs_country(result.get("country"))
    st.session_state[_discogs_fill_key(identity)] = merged

    catalog = clean_text(merged.get("catalog_number"))
    year = patch_release_year(merged.get("release_year"))
    labels = merged.get("label_names") or []
    if isinstance(labels, str):
        labels = [labels]
    label_name = next(
        (clean_text(item) for item in labels if clean_text(item)),
        None,
    )
    pressing = _pressing_type_from_discogs_fill(merged)
    media = review_media_from_discogs(
        merged.get("format") or merged.get("format_detail"),
        media_type=merged.get("media_type"),
    )
    if media:
        merged["media_type"] = media
        st.session_state[_discogs_fill_key(identity)] = merged
    remember_review_save_patch(
        identity,
        identity_status_display="Filled",
        identity_status="filled_manual",
        catalog_display=catalog or None,
        effective_catalog_number=catalog or None,
        region_display=clean_text(merged.get("region")) or None,
        effective_region=clean_text(merged.get("region")) or None,
        release_year_display=str(year) if year is not None else None,
        effective_release_year=year,
        effective_pressing_type=pressing,
        effective_media_type=media,
        media_type=media,
        media_display=(
            MEDIA_OPTION_LABELS.get(media, media) if media else None
        ),
        label_display=label_name,
        discogs_thumb_url=clean_text(merged.get("discogs_thumb_url")) or None,
        review_progress=PROGRESS_PROCESSED,
        recent_change_display="✓",
    )
    subject = collector_save_subject(
        marketplace=marketplace,
        catalog=None,
        matrix=(
            clean_text(merged.get("matrix_number"))
            or catalog
            or None
        ),
        title=None,
        album_title=clean_text(
            merged.get("display_title") or merged.get("title") or card.get("title")
        ),
        listing_id=listing_id,
    )
    set_notification(f"Filled {subject} from Discogs.")
    # Full app rerun so AgGrid Status (✓/✎) picks up the session patch.
    # Editor stays one fragment for media typing; intentional writes sync the table.
    st.rerun(scope="app")


_DISCOGS_JOBS: dict[str, str] = {}
_DISCOGS_JOB_LOCK = threading.Lock()


def _discogs_job_state(identity: str) -> str | None:
    """Background Discogs search state for one listing."""
    with _DISCOGS_JOB_LOCK:
        return _DISCOGS_JOBS.get(identity)


def _clear_discogs_job(identity: str) -> None:
    """Forget a finished background search so a retry can start."""
    with _DISCOGS_JOB_LOCK:
        _DISCOGS_JOBS.pop(identity, None)
        _COVER_JOBS.discard(identity)


_COVER_JOBS: set[str] = set()


def _ensure_cover_job(
    identity: str,
    marketplace: str,
    listing_id: str,
    shortlist: list[dict[str, Any]],
) -> None:
    """Fill missing covers after the row is already on screen."""
    with _DISCOGS_JOB_LOCK:
        if identity in _COVER_JOBS:
            return
        _COVER_JOBS.add(identity)
    payload = [dict(hit) for hit in shortlist if isinstance(hit, dict)]

    def work() -> None:
        try:
            client = DiscogsClient(timeout=8.0)
            updated: list[dict[str, Any]] = []
            looked_up = 0
            changed = False
            for hit in payload:
                if not _shortlist_needs_cover([hit]) or looked_up >= 3:
                    updated.append(hit)
                    continue
                looked_up += 1
                try:
                    fields = _cover_fields(client.get_release(int(hit["id"])))
                except Exception:
                    updated.append(hit)
                    continue
                card = dict(hit)
                if fields.get("thumb") and not str(card.get("thumb") or "").strip():
                    card["thumb"] = fields["thumb"]
                    changed = True
                if fields.get("label") and not card.get("label"):
                    card["label"] = list(fields["label"])
                    changed = True
                updated.append(card)
            if changed:
                _save_shortlist_covers(marketplace, listing_id, updated)
        except Exception:
            return

    threading.Thread(
        target=work,
        name=f"discogs-cover-{identity}",
        daemon=True,
    ).start()


def _ensure_discogs_job(
    identity: str,
    marketplace: str,
    listing_id: str,
    media_type: str | None = None,
) -> None:
    """Search Discogs off the page thread so another row can be opened."""
    with _DISCOGS_JOB_LOCK:
        if identity in _DISCOGS_JOBS:
            return
        _DISCOGS_JOBS[identity] = "running"
    engine = get_engine()

    def work() -> None:
        state = "done"
        try:
            research_listing_identity(
                engine,
                marketplace=marketplace,
                listing_id=listing_id,
                media_type=media_type,
            )
        except DiscogsRateLimitError:
            state = "rate_limit"
        except Exception:
            state = "failed"
        with _DISCOGS_JOB_LOCK:
            _DISCOGS_JOBS[identity] = state

    threading.Thread(
        target=work,
        name=f"discogs-{identity}",
        daemon=True,
    ).start()


@st.fragment(run_every="1s")
def _poll_discogs_search(identity: str) -> None:
    """Paint the search line; refresh the shortlist when Discogs returns."""
    state = _discogs_job_state(identity) or "running"
    if state == "running":
        st.caption("Searching Discogs for this sale…")
        return
    # A click on another row already replaced this one. Do not
    # rerun the page back onto the listing whose search just ended.
    if _current_listing_identity() != identity:
        _clear_discogs_job(identity)
        return
    search_key = f"_discogs_live:{identity}"
    if state == "done":
        st.session_state[search_key] = "done"
        log_review_save_timing(
            "discogs_done",
            identity=identity,
            invalidated=False,
        )
    elif state == "rate_limit":
        st.session_state[search_key] = "rate_limit"
    else:
        st.session_state[search_key] = "failed"
    _clear_discogs_job(identity)
    # Do not clear load_records — same contract as Use this / save patches.
    st.rerun(scope="fragment")


_BOX_SET_MEDIA = {"CD_BOX_SET", "LP_BOX_SET", "CASSETTE_BOX_SET"}


def _open_media_choice(identity: str) -> str:
    """Media the open form already picked, before Save writes it."""
    prefix = f"editor:{identity}:"
    for key, value in st.session_state.items():
        text = str(key)
        if text.startswith(prefix) and "manual_media_type" in text:
            chosen = clean_text(value)
            if chosen and chosen != "Automatic / unset":
                return chosen
    return ""


def _resolved_review_media(selected: pd.Series, identity: str) -> str:
    """The format on the open menu, then a saved choice, then the title.

    Changing the menu off every bulk-lot type opens Discogs on this pass.
    A leftover pile stays a bulk lot until that menu names a real format.
    """
    live = _open_media_choice(identity)
    if live and live != "Automatic / unset":
        return live
    chosen = clean_text(collector_value(selected, "manual_media_type"))
    if chosen and chosen != "Automatic / unset":
        return chosen
    hint_media, _hint_catalog, hint_lot = title_classification(selected.get("title"))
    hinted = clean_text(hint_media)
    if hinted and not hint_lot:
        return hinted
    if hint_lot or as_boolean(selected.get("job_lot")):
        return "BULK_LOT"
    return clean_text(
        selected.get("effective_media_type") or selected.get("media_type")
    ) or hinted


def _skips_discogs_search(media: str) -> bool:
    """A bulk pile, a photo, or a magazine has no Discogs pressing."""
    code = clean_text(media).upper()
    if not code or code == "AUTOMATIC / UNSET":
        return False
    if code in PAPER_MEDIA:
        return True
    return bulk_lot_media(code)


def render_identity_shortlist(
    selected: pd.Series,
    *,
    account_context: AccountContext,
    identity: str,
    chosen_media: str = "",
) -> None:
    """Inline Discogs chooser for flagged rows. Never a popup."""
    del account_context
    if not chosen_media:
        chosen_media = _resolved_review_media(selected, identity)
    if _skips_discogs_search(chosen_media):
        st.info(
            "Bulk lot — leftover box or mixed pile, not an individual Discogs pressing."
            if bulk_lot_media(chosen_media)
            else "This is a photo or other non-record. Discogs search stays off."
        )
        listing_image = clean_text(selected.get("listing_image_url"))
        if listing_image:
            st.image(listing_image, caption="Listing", width=280)
        return
    status = clean_text(selected.get("identity_status"))
    if status not in {"filled_auto", "filled_manual", "needs_review", "unmatched"}:
        status = "unmatched"
    media_memory = f"_discogs_media:{identity}"
    previous_media = st.session_state.get(media_memory)
    switched_off_lot = previous_media != chosen_media and (
        _skips_discogs_search(str(previous_media or ""))
        or (previous_media is None and as_boolean(selected.get("job_lot")))
    )
    if switched_off_lot and status not in {"filled_auto", "filled_manual"}:
        _clear_discogs_job(identity)
        st.session_state.pop(f"_discogs_live:{identity}", None)
        st.session_state[f"_discogs_force:{identity}"] = True
    st.session_state[media_memory] = chosen_media
    listing_image = clean_text(selected.get("listing_image_url"))
    listing_media = clean_text(
        selected.get("effective_media_type") or selected.get("media_type")
    )
    hint_media, _hint_catalog, _hint_lot = title_classification(
        selected.get("title")
    )
    hint_code = clean_text(hint_media).upper()
    if listing_media.upper() not in PAPER_MEDIA and hint_code in PAPER_MEDIA:
        listing_media = clean_text(hint_media)
    if chosen_media and not _skips_discogs_search(chosen_media):
        listing_media = chosen_media
    elif hint_code in _BOX_SET_MEDIA:
        listing_media = clean_text(hint_media)
    shortlist = []
    agrees = False
    force_key = f"_discogs_force:{identity}"
    if status in {"needs_review", "unmatched"}:
        shortlist = load_identity_shortlist(
            str(selected["marketplace"]),
            str(selected["listing_id"]),
        )
        listing_token = listing_identity_catalog(
            stored=clean_text(selected.get("catalog_number"))
            or clean_text(selected.get("effective_catalog_number"))
            or None,
            title=clean_text(selected.get("title")) or None,
            artist=clean_text(selected.get("artist")) or None,
            media_type=listing_media,
            infer=False,
        )
        forced_search = bool(st.session_state.pop(force_key, None))
        if forced_search:
            shortlist = []
        agrees = bool(shortlist) and shortlist_agrees_with_listing(
            selected.get("title"),
            shortlist,
            listing_token,
        )
        if shortlist and agrees:
            shortlist = [
                hit
                for hit in shortlist
                if shortlist_agrees_with_listing(
                    selected.get("title"),
                    [hit],
                    listing_token,
                )
            ]
    if (
        status in {"needs_review", "unmatched"}
        and _shortlist_needs_cover(shortlist)
    ):
        _ensure_cover_job(
            identity,
            str(selected["marketplace"]),
            str(selected["listing_id"]),
            shortlist,
        )
    discogs_thumb = ""
    if status in {"filled_auto", "filled_manual"}:
        discogs_thumb = clean_text(selected.get("discogs_thumb_url"))
    else:
        for hit in visible_shortlist_hits(shortlist, title=str(selected.get("title") or "")):
            formats = hit.get("format") or []
            if isinstance(formats, str):
                formats = [formats]
            if listing_media_compatible(
                listing_media,
                " ".join(str(item) for item in formats),
            ):
                discogs_thumb = clean_text(hit.get("thumb"))
                if discogs_thumb:
                    break
    photo_columns = st.columns(2)
    with photo_columns[0]:
        if listing_image:
            st.image(listing_image, caption="Listing", width=160)
        else:
            st.caption("No listing photo stored.")
    with photo_columns[1]:
        if discogs_thumb:
            st.image(discogs_thumb, caption="Discogs", width=160)
    if listing_media.upper() in PAPER_MEDIA:
        st.info(
            "This is a photo or other non-record. "
            "Discogs search stays off so the unmatched records can move."
        )
        return

    _render_catalog_search(
        identity=identity,
        artist=clean_text(selected.get("artist")) or None,
        title=clean_text(selected.get("title")) or None,
        listing_media=listing_media,
        listing_image=listing_image or None,
    )
    catalog_hits = st.session_state.get(f"_catalog_hits:{identity}") or []
    if catalog_hits:
        typed = clean_text(st.session_state.get(f"_catalog_typed:{identity}"))
        scoped = listing_search_artist(
            clean_text(selected.get("artist")) or None,
            clean_text(selected.get("title")) or None,
        )
        if query_is_year(typed) and scoped:
            st.caption(
                f"{typed} lists every release Discogs dates to that year for {scoped}, "
                "including compilations and appearances. All formats are showing. "
                "Pick the cover, then Use this."
            )
        elif scoped:
            st.caption(
                f"“{typed}” under {scoped}, "
                "including compilations and appearances. Pick the cover, then Use this."
            )
        else:
            st.caption(f"“{typed}”. Pick the cover, then Use this.")
        _render_catalog_shelf(
            list(catalog_hits),
            marketplace=str(selected["marketplace"]),
            listing_id=str(selected["listing_id"]),
            identity=identity,
            listing_media=listing_media,
            key_prefix="catalog-choose",
        )

    if status not in {"needs_review", "unmatched"}:
        if st.session_state.get(f"_finish_condition:{identity}"):
            st.info(
                "Matched. This listing stays open. Set the media and cover condition below, then Save."
            )
        return

    search_key = f"_discogs_live:{identity}"
    jukebox_catalog = jukebox_promo_catalog(clean_text(selected.get("title")))
    named_release = bool(
        listing_identity_catalog(
            stored=clean_text(selected.get("catalog_number"))
            or clean_text(selected.get("effective_catalog_number"))
            or None,
            title=clean_text(selected.get("title")) or None,
            artist=clean_text(selected.get("artist")) or None,
            media_type=listing_media,
        )
        or known_album_phrase(clean_text(selected.get("title")))
    )
    # A title with no catalog and no album name cannot hit Discogs.
    # A catalog Discogs already searched and stored empty must not be
    # searched again just because the page was opened.
    already_searched = False
    if (
        not shortlist
        and status == "unmatched"
        and named_release
        and not forced_search
    ):
        already_searched = discogs_search_already_finished(
            str(selected["marketplace"]),
            str(selected["listing_id"]),
        )
    if (
        not shortlist
        and status == "unmatched"
        and not forced_search
        and (jukebox_catalog or not named_release or already_searched)
        and st.session_state.get(search_key) != "done"
    ):
        st.session_state[search_key] = "done"
    if not shortlist and st.session_state.get(search_key) != "done":
        if st.session_state.get(search_key) in {"rate_limit", "failed"}:
            if st.session_state.get(search_key) == "rate_limit":
                st.warning("Discogs rate limit — wait a minute, then search again.")
            else:
                st.warning(
                    "Discogs did not finish this search. The sale is still here — search again."
                )
            if st.button("Search this listing again", key=f"discogs-retry:{identity}"):
                clear_discogs_defer(identity)
                st.session_state.pop(search_key, None)
                _clear_discogs_job(identity)
                st.rerun()
            return
        if discogs_deferred(identity):
            st.caption(
                "Discogs search is waiting until you ask for this listing."
            )
            if st.button(
                "Search this listing",
                key=f"discogs-search-deferred:{identity}",
            ):
                clear_discogs_defer(identity)
                st.session_state.pop(search_key, None)
                _clear_discogs_job(identity)
                st.rerun()
            return
        _ensure_discogs_job(
            identity,
            str(selected["marketplace"]),
            str(selected["listing_id"]),
            chosen_media,
        )
        _poll_discogs_search(identity)
        return

    shortlist = shortlist or load_identity_shortlist(
        str(selected["marketplace"]),
        str(selected["listing_id"]),
    )
    if not shortlist:
        if st.session_state.get(search_key) == "done":
            st.warning(
                "This listing title did not match a Discogs release. "
                "Look up a year, album, or catalog above, "
                "or mark the sale matched from the form."
            )
        else:
            st.caption("This listing has not been searched on Discogs yet.")
        if st.button("Search this listing", key=f"discogs-search:{identity}"):
            clear_discogs_defer(identity)
            st.session_state.pop(search_key, None)
            _clear_discogs_job(identity)
            st.rerun()
        return

    st.markdown("**Discogs candidates** — LP, EP / 7\", and CD are separate options. Match the listing photo.")
    if not agrees:
        if st.button("Search this listing", key=f"discogs-search-open:{identity}"):
            clear_discogs_defer(identity)
            st.session_state[force_key] = True
            st.session_state.pop(f"_discogs_live:{identity}", None)
            _clear_discogs_job(identity)
            st.rerun()
    shown_hits = visible_shortlist_hits(
        shortlist,
        title=str(selected.get("title") or ""),
    )
    if not shown_hits:
        st.caption(
            "None of the stored candidates is the album named in this title."
        )
        if st.button("Search this listing", key=f"discogs-search-filtered:{identity}"):
            clear_discogs_defer(identity)
            st.session_state[force_key] = True
            st.session_state.pop(f"_discogs_live:{identity}", None)
            _clear_discogs_job(identity)
            st.rerun()
        return
    _render_choice_cards(
        shown_hits,
        marketplace=str(selected["marketplace"]),
        listing_id=str(selected["listing_id"]),
        identity=identity,
        listing_media=listing_media,
        key_prefix="identity-choose",
    )


def render_listing_editor(
    dataframe: pd.DataFrame,
    account_context: AccountContext,
) -> None:
    """Open the selected listing under the table."""
    if (
        _selected_listing_row(dataframe)
        is None
    ):
        st.caption(
            "Select a table row, click a chart point, or use the sidebar search to open its details."
        )
        return

    _render_listing_editor_body(
        dataframe,
        account_context,
    )


@st.fragment
def _render_listings_workspace(
    filtered_records: pd.DataFrame,
    records: pd.DataFrame,
    account_context: AccountContext,
    *,
    page_size: int,
    page_count: int,
) -> None:
    """Paginate, grid, and editor — fragment so row clicks skip sidebar reload."""
    page_number = int(st.session_state.get("_listing_page") or 1)
    page_number = min(max(1, page_number), max(1, page_count))
    start_index = (page_number - 1) * page_size
    end_index = start_index + page_size
    page_rows = (
        filtered_records.iloc[start_index:end_index]
        .copy()
        .reset_index(drop=True)
    )
    filter_revision = int(st.session_state.get("_filter_revision", 0))
    row_signature = int(
        pd.util.hash_pandas_object(
            page_rows[["marketplace", "listing_id"]],
            index=False,
        ).sum()
    )
    table_selection_revision = int(
        st.session_state.get(TABLE_SELECTION_REVISION_KEY, 0)
    )
    st.session_state["_listing_table_rerun_scope"] = "fragment"
    try:
        render_pagination(
            page_number,
            page_count,
            key_prefix=f"collector_pagination:{filter_revision}",
        )
        render_listing_table(
            page_rows,
            key=(
                "listings:"
                f"{filter_revision}:"
                f"{page_number}:"
                f"{row_signature}:"
                f"{table_selection_revision}"
            ),
        )
        render_listing_editor(records, account_context)
    finally:
        st.session_state.pop("_listing_table_rerun_scope", None)



@st.fragment
def _render_listing_editor_body(
    dataframe: pd.DataFrame,
    account_context: AccountContext,
) -> None:
    """Render the editor for the stable selected identity."""
    # Fragment-scoped Save / Use this never re-enter the page header, so the
    # toast has to render here too.
    render_pending_notification()
    selected = _selected_listing_row(
        dataframe
    )

    if selected is None:
        st.info(
            "That listing is no longer in this view."
        )
        return

    marketplace = selected[
        "marketplace"
    ]

    listing_id = selected[
        "listing_id"
    ]

    identity = listing_identity(
        marketplace,
        listing_id,
    )
    selected = merge_discogs_fill_into_row(
        selected,
        identity,
    )

    revision_key = (
        f"_editor_revision:{identity}"
    )

    revision = int(
        st.session_state.get(
            revision_key,
            0,
        )
    )

    key_prefix = (
        f"editor:{identity}:{revision}:facts:"
    )
    media_automatic = automatic_media_type(selected, MEDIA_OPTIONS)
    catalog_automatic = automatic_catalog(selected)
    region_automatic = automatic_region(selected, REGION_OPTIONS)
    disc_automatic = automatic_disc_count(selected)
    pressing_type_automatic = automatic_pressing_type(
        selected,
        PRESSING_TYPE_OPTIONS,
    )
    pressing_group_automatic = derive_pressing_token(
        override=clean_text(
            collector_value(selected, "manual_pressing_group")
        )
        or None,
        catalog_number=clean_text(selected.get("catalog_number"))
        or clean_text(selected.get("effective_catalog_number"))
        or None,
        title=clean_text(selected.get("title")) or None,
    ) or automatic_pressing_group(selected)
    sale_automatic = automatic_sale_type(selected, SALE_TYPE_OPTIONS)

    st.divider()

    if st.session_state.get("_editor_outside_filter"):
        st.caption(
            "This sale left the current filter. It stays open so you can finish the condition and Save. Close leaves it."
        )

    heading_columns = st.columns(
        [5, 1, 1]
    )

    with heading_columns[0]:
        st.subheader(
            selected["title"]
            or listing_id
        )

        st.markdown(
            (
                '<div class="collector-subtle">'
                f"{marketplace} · "
                f"{listing_id} · "
                f"{selected['seller']}"
                "</div>"
            ),
            unsafe_allow_html=True,
        )

    with heading_columns[1]:
        if selected["auction_url"]:
            st.link_button(
                "Open listing ↗",
                selected["auction_url"],
                width="stretch",
            )

    with heading_columns[2]:
        if st.button(
            "Close",
            key=f"clear_listing:{identity}",
            width="stretch",
            help="Close this listing. The match and saved grades stay.",
        ):
            _request_clear_listing_identity()
            st.rerun(scope="app")

    summary_columns = st.columns(6)
    offer_sale = (
        clean_text(selected.get("sale_type_display")).upper()
        == "FIXED_PRICE_OBO"
    )

    summary_columns[0].metric(
        "Original price" if offer_sale else "Starting price",
        format_money(
            selected["starting_local"],
            selected["currency_display"],
        ),
    )

    summary_columns[1].metric(
        "Accepted price" if offer_sale else "Sale price before tax",
        format_money(
            selected["hammer_local"],
            selected["currency_display"],
        ),
    )

    summary_columns[2].metric(
        "Tax",
        format_money(
            selected["tax_local"],
            selected["currency_display"],
        ),
    )

    summary_columns[3].metric(
        "Total with tax",
        format_money(
            selected["total_local"],
            selected["currency_display"],
        ),
    )

    summary_columns[4].metric(
        "Total USD",
        format_usd(
            selected["total_usd"]
        ),
    )

    bid_count = selected["bid_count_display"]
    summary_columns[5].metric(
        "Bids",
        "—"
        if pd.isna(bid_count)
        else int(bid_count),
    )

    if offer_sale:
        st.caption(
            "Accepted price is the amount before shipping. For USD, tax is 6.25% of that price."
        )

    st.caption(
        auction_timeline_caption(
            selected["opening_display"],
            selected["closing_display"],
            selected.get("marketplace"),
        )
    )

    st.caption(
        " · ".join(
            (
                (
                    "Detail: "
                    f"{selected['detail_status_display'] or 'not available'}"
                ),
                (
                    "Identity: "
                    f"{selected.get('identity_status_display') or 'Unmatched'}"
                ),
                (
                    "Overlap: "
                    f"{selected.get('overlap_display') or '—'}"
                ),
                (
                    "Label: "
                    f"{clean_text(selected.get('label_display')) or '—'}"
                ),
                (
                    "Year: "
                    f"{clean_text(selected.get('release_year_display')) or '—'}"
                ),
                (
                    "Pressing key: "
                    f"{clean_text(selected.get('pressing_token')) or 'not assigned'}"
                ),
                (
                    "Cycles: "
                    + (
                        str(int(selected["listing_cycles"]))
                        if pd.notna(selected.get("listing_cycles"))
                        else "—"
                    )
                ),
                (
                    "Days to sell: "
                    + (
                        str(int(selected["days_to_sell"]))
                        if pd.notna(selected.get("days_to_sell"))
                        else "—"
                    )
                ),
            )
        )
    )

    saved_media_type = clean_text(
        collector_value(
            selected,
            "manual_media_type",
        )
    )
    media_automatic_choice = media_automatic
    is_lot = as_boolean(selected.get("job_lot"))

    # Whole editor is @st.fragment: media changes, Use this, Save, and
    # Mark matched rerun only this block (see scope="fragment" below).
    media_key = key_prefix + "manual_media_type"
    if not saved_media_type:
        media_key += ":" + (media_automatic_choice or "auto")
    manual_media_type = optional_selectbox(
        "Media type",
        MEDIA_OPTIONS,
        form_choice(
            saved_media_type,
            media_automatic_choice,
            MEDIA_OPTIONS,
        ),
        key=media_key,
        help=(
            "LP, CD, EP, and cassette bulk lots are piles of that format. "
            "Mixed bulk lot is a pile with more than one of those. "
            "Magazine bulk lot is a pile of magazines. "
            "Choose the formats, then enter how many of each. "
            "Bulk lot is a pile with no single format. "
            "The grades below follow the format you pick."
        ),
        format_func=lambda value: MEDIA_OPTION_LABELS.get(
            value, value
        ),
    )

    render_identity_shortlist(
        selected,
        account_context=account_context,
        identity=identity,
        chosen_media=manual_media_type,
    )

    lot_mode = bulk_lot_media(manual_media_type) or (
        is_lot and clean_text(manual_media_type) in {"", "Automatic / unset"}
    )
    paper_mode = clean_text(manual_media_type).upper() in PAPER_MEDIA
    mixed_lot = False
    lot_mix_counts = None
    if lot_mode:
        st.subheader("Bulk lot review")
        lot_kind = clean_text(selected.get("lot_format"))
        mixed_lot = clean_text(manual_media_type) == "MIXED_BULK_LOT"
        manual_catalog_number = ""
        manual_region = "Automatic / unset"
        manual_pressing_type = "Automatic / unset"
        manual_pressing_group = ""
        if mixed_lot:
            st.caption(
                "This sale has more than one format. "
                "Choose the formats in the pile, then enter how many of each. "
                "Discogs identity stays off."
            )
            title_mix = lot_mix_from_title(selected.get("title"))
            saved_mix = lot_mix_from_notes(
                collector_value(selected, "manual_completeness_notes")
            )
            initial_mix = saved_mix or title_mix
            mix_formats = ("LP", "EP", "CD", "Cassette")
            mix_key = key_prefix + "lot_mix_formats"
            if mix_key not in st.session_state:
                st.session_state[mix_key] = [
                    name for name in mix_formats if name in initial_mix
                ]
            chosen_formats = st.multiselect(
                "Formats in this lot",
                list(mix_formats),
                key=mix_key,
                help=(
                    "Pick every format in the pile. "
                    "A count appears for each one you pick."
                ),
            )
            mix_nouns = {
                "LP": "LPs",
                "EP": "EPs",
                "CD": "CDs",
                "Cassette": "Cassettes",
            }
            lot_mix_counts = {}
            if chosen_formats:
                count_columns = st.columns(len(chosen_formats))
                for column, name in zip(count_columns, chosen_formats):
                    with column:
                        # 20000 covers a warehouse-sized pile such as 1600 CDs.
                        lot_mix_counts[name] = int(
                            st.number_input(
                                mix_nouns[name],
                                min_value=0,
                                max_value=20000,
                                value=int(initial_mix.get(name) or 0),
                                step=1,
                                key=key_prefix + f"lot_mix_count:{name}",
                            )
                        )
            else:
                st.caption("Choose at least one format.")
            manual_disc_count = sum(lot_mix_counts.values())
        else:
            counted = lot_count_noun(manual_media_type, lot_kind)
            counted_label = (
                counted if counted in {"CDs", "EPs"} else counted.lower()
            )
            if counted_reference_lot(selected):
                st.caption(
                    "The title already counts the pieces and names the format. "
                    "Condition starts at VG+ and the verdict is Reference only, "
                    "so this past sale is processed. "
                    "Change either one when this pile is different. "
                    "Discogs identity stays off."
                )
            else:
                st.caption(
                    "This sale is not one title. "
                    f"Count the {counted_label}, "
                    "give the pile one grade, and save. "
                    "Discogs identity stays off. "
                    + (
                        f"Lot format: {lot_kind}."
                        if lot_kind
                        else "No LP, cassette, CD, EP, or magazine format is in the title, so this lot stays under All."
                    )
                )
            # Same ceiling as a mixed lot. A 1600-CD pile is a normal count.
            manual_disc_count = st.number_input(
                f"{counted} in the lot",
                min_value=0,
                max_value=20000,
                value=form_disc_count(
                    collector_value(
                        selected,
                        "manual_disc_count",
                    ),
                    disc_automatic,
                ),
                step=1,
                help=f"How many {counted_label} are in this sale.",
                key=automatic_widget_key(
                    key_prefix + "lot_record_count",
                    collector_value(selected, "manual_disc_count"),
                    disc_automatic,
                ),
            )
    elif paper_mode:
        st.caption(
            "This is not a record. One condition is enough. "
            "Discogs identity stays off."
        )
        manual_catalog_number = ""
        manual_region = "Automatic / unset"
        manual_disc_count = 0
        manual_pressing_type = "Automatic / unset"
        manual_pressing_group = ""
    else:
        st.subheader(
            "Pressing identification"
        )

        core_columns = st.columns(4)

        with core_columns[0]:
            saved_catalog = collector_value(
                selected,
                "manual_catalog_number",
            )
            catalog_shown = form_text(
                saved_catalog,
                catalog_automatic,
            )
            catalog_key = key_prefix + "manual_catalog_number"
            if is_missing(saved_catalog):
                catalog_key += ":" + catalog_shown
            manual_catalog_number = st.text_input(
                "Catalog / matrix number",
                value=catalog_shown,
                key=catalog_key,
                help=(
                    "The label catalog, then the deadwax matrix when "
                    "Discogs or the seller description has one."
                ),
            )

        with core_columns[1]:
            saved_region = collector_value(
                selected,
                "manual_region",
            )
            manual_region = optional_selectbox(
                "Region",
                REGION_OPTIONS,
                form_choice(
                    saved_region,
                    region_automatic,
                    REGION_OPTIONS,
                ),
                key=automatic_widget_key(
                    key_prefix + "manual_region",
                    saved_region,
                    region_automatic,
                ),
            )

        saved_disc_count = safe_int(
            collector_value(selected, "manual_disc_count")
        )
        tape_release = _is_cassette(manual_media_type) and not bulk_lot_media(
            manual_media_type
        )
        piece_automatic = automatic_disc_count(
            selected,
            manual_media_type,
        )
        disc_count_key = key_prefix + "manual_disc_count"
        if not saved_disc_count:
            disc_count_key += ":" + str(piece_automatic or 0)
        with core_columns[2]:
            manual_disc_count = st.number_input(
                "Tape count" if tape_release else "Disc count",
                min_value=0,
                max_value=100,
                value=form_disc_count(
                    collector_value(
                        selected,
                        "manual_disc_count",
                    ),
                    piece_automatic,
                ),
                step=1,
                help=(
                    "How many tapes are in this cassette release. "
                    "One tape is 1 unless the listing states another number."
                    if tape_release
                    else
                    "How many discs this release contains. "
                    "A single LP is 1. A double LP is 2."
                ),
                key=disc_count_key,
            )

        saved_pressing_type = clean_text(
            collector_value(
                selected,
                "manual_pressing_type",
            )
        )
        pressing_type_key = key_prefix + "manual_pressing_type"
        if not saved_pressing_type:
            pressing_type_key += ":" + (pressing_type_automatic or "auto")
        with core_columns[3]:
            manual_pressing_type = optional_selectbox(
                "Pressing type",
                PRESSING_TYPE_OPTIONS,
                form_choice(
                    saved_pressing_type,
                    pressing_type_automatic,
                    PRESSING_TYPE_OPTIONS,
                ),
                help=(
                    "First pressing means this copy's year is the "
                    "earliest release date of this record. A later "
                    "year is a later press. 180 gram and new vinyl "
                    "copies are later presses. A promo stays a promo."
                ),
                format_func=lambda value: pressing_type_label(
                    value,
                    pressing_menu_year(
                        pressing_year=selected.get("effective_release_year"),
                        title=selected.get("title"),
                        pressing_type=pressing_type_automatic
                        or selected.get("effective_pressing_type"),
                    ),
                ),
                key=pressing_type_key,
            )

        saved_pressing_group = clean_text(
            collector_value(
                selected,
                "manual_pressing_group",
            )
        )
        pressing_group_key = key_prefix + "manual_pressing_group"
        if not saved_pressing_group:
            pressing_group_key += ":" + (pressing_group_automatic or "auto")
        manual_pressing_group = st.text_input(
            "Pressing group",
            value=form_text(
                saved_pressing_group,
                pressing_group_automatic,
            ),
            placeholder=(
                "Optional canonical matrix/catalog identity"
            ),
            help=(
                "Listings with the same normalized value are grouped "
                "even when their titles differ."
            ),
            key=pressing_group_key,
        )

    shown_media = clean_text(manual_media_type)
    if shown_media in {"", "Automatic / unset"}:
        shown_media = clean_text(media_automatic)
    if lot_mode and not bulk_lot_media(shown_media):
        shown_media = "BULK_LOT"
    profile = condition_profile(shown_media)
    grade_options = condition_grade_options(profile["scale"])
    grade_help = profile["help"] or None
    sealed_current = form_flag(
        selected,
        "manual_sealed",
        "effective_sealed",
    )
    if (
        is_missing(sealed_current)
        and stated_completeness("", selected.get("title")).get("sealed") is True
    ):
        sealed_current = True
    sealed_widget_key = automatic_widget_key(
        key_prefix + "manual_sealed",
        collector_value(selected, "manual_sealed"),
        sealed_current,
    )
    live_sealed = st.session_state.get(sealed_widget_key)
    if live_sealed == "Yes":
        copy_is_sealed = True
    elif live_sealed in {"No", "Automatic / unset"}:
        copy_is_sealed = False
    else:
        copy_is_sealed = (
            not is_missing(sealed_current) and bool(as_boolean(sealed_current))
        )
    seal_grades = copy_is_sealed and profile["kind"] not in {"lot", "paper"}
    sealed_grade_options = (
        grades_when_sealed(grade_options) if seal_grades else grade_options
    )
    sealed_grade_help = "A sealed copy is graded S."
    st.subheader(
        "Condition and assessment"
    )
    if profile["caption"]:
        st.caption(profile["caption"])
    if seal_grades:
        st.caption(
            f"A sealed copy is S on the {profile['media_label'].lower()} "
            f"and the {profile['cover_label'].lower()}."
        )
    elif st.session_state.get(f"_finish_condition:{identity}"):
        st.caption(
            "Set the grades for this copy, then Save."
            if profile["kind"] != "lot"
            else "Set one grade for the pile, then Save."
        )
    seller_copy = parse_seller_report(selected.get("seller_report_text"))
    side_notes = seller_copy.get("side_notes") or []
    if side_notes:
        st.caption("Seller copy: " + " · ".join(side_notes))
    verdict_columns = st.columns(4)
    with verdict_columns[0]:
        saved_media_grade = collector_value(
            selected,
            "manual_condition_media",
        )
        automatic_media_grade = automatic_lot_condition(selected)
        media_grade_key = automatic_widget_key(
            key_prefix
            + "manual_condition_media:"
            + profile["kind"],
            saved_media_grade,
            automatic_media_grade,
        )
        if seal_grades:
            media_grade_key += ":sealed"
            st.session_state[media_grade_key] = SEALED_GRADE
            manual_condition_media = st.selectbox(
                profile["media_label"],
                sealed_grade_options,
                key=media_grade_key,
                disabled=True,
                help=sealed_grade_help,
            )
        else:
            manual_condition_media = optional_selectbox(
                profile["media_label"],
                grade_options,
                form_choice(
                    saved_media_grade,
                    automatic_media_grade,
                    grade_options,
                ),
                help=grade_help,
                key=media_grade_key,
            )
    with verdict_columns[1]:
        saved_cover_grade = collector_value(
            selected,
            "manual_condition_cover",
        )
        automatic_cover_grade = (
            clean_text(selected.get("effective_condition_cover")) or None
        )
        if profile["kind"] in {"lot", "paper"}:
            manual_condition_cover = "Automatic / unset"
        elif seal_grades:
            cover_grade_key = automatic_widget_key(
                key_prefix
                + "manual_condition_cover:"
                + profile["kind"],
                saved_cover_grade,
                automatic_cover_grade,
            ) + ":sealed"
            st.session_state[cover_grade_key] = SEALED_GRADE
            manual_condition_cover = st.selectbox(
                profile["cover_label"],
                sealed_grade_options,
                key=cover_grade_key,
                disabled=True,
                help=sealed_grade_help,
            )
        else:
            manual_condition_cover = optional_selectbox(
                profile["cover_label"],
                grade_options,
                form_choice(
                    saved_cover_grade,
                    automatic_cover_grade,
                    grade_options,
                ),
                help=grade_help,
                key=automatic_widget_key(
                    key_prefix
                    + "manual_condition_cover:"
                    + profile["kind"],
                    saved_cover_grade,
                    automatic_cover_grade,
                ),
            )
    with verdict_columns[2]:
        manual_importance_score = st.number_input(
            "Importance score",
            min_value=0,
            max_value=100,
            value=form_disc_count(
                collector_value(
                    selected,
                    "manual_importance_score",
                ),
                safe_int(selected.get("effective_importance_score")) or 0,
            ),
            step=1,
            key=(
                key_prefix
                + "manual_importance_score"
            ),
        )
    with verdict_columns[3]:
        saved_verdict = collector_value(selected, "manual_verdict")
        verdict_automatic = automatic_lot_verdict(selected)
        manual_verdict = optional_selectbox(
            "Verdict",
            VERDICT_OPTIONS,
            form_choice(
                saved_verdict,
                verdict_automatic,
                VERDICT_OPTIONS,
            ),
            key=automatic_widget_key(
                key_prefix + "manual_verdict",
                saved_verdict,
                verdict_automatic,
            ),
            format_func=lambda value: {
                "PASS": "Pass",
                "WATCH": "Watch",
                "REFERENCE_ONLY": "Reference only",
                "REJECT": "Reject",
            }.get(value, value),
        )
    manual_completeness_notes = st.text_area(
        "Completeness / pressing notes",
        value=notes_without_lot_mix(
            notes_without_pack_facts(
                collector_value(
                    selected,
                    "manual_completeness_notes",
                )
            )
        ),
        height=110,
        key=(
            key_prefix
            + "manual_completeness_notes"
        ),
    )
    manual_collector_notes = st.text_area(
        "Collector notes",
        value=clean_text(
            collector_value(
                selected,
                "manual_collector_notes",
            )
        ),
        height=140,
        key=(
            key_prefix
            + "manual_collector_notes"
        ),
    )

    st.subheader(
        "Sale and collection"
    )

    sale_columns = st.columns(5)

    with sale_columns[0]:
        manual_sale_type = optional_selectbox(
            "Sale type",
            SALE_TYPE_OPTIONS,
            form_choice(
                collector_value(
                    selected,
                    "manual_sale_type",
                ),
                sale_automatic,
                SALE_TYPE_OPTIONS,
            ),
            key=(
                key_prefix
                + "manual_sale_type"
            ),
        )

    with sale_columns[1]:
        in_collection = st.checkbox(
            "In my collection",
            value=as_boolean(
                collector_value(
                    selected,
                    "in_collection",
                )
            ),
            key=(
                key_prefix
                + "in_collection"
            ),
        )

    existing_purchase_date = pd.to_datetime(
        collector_value(
            selected,
            "purchase_date",
        ),
        errors="coerce",
    )

    with sale_columns[2]:
        purchase_date = st.date_input(
            "Purchase date",
            value=(
                existing_purchase_date.date()
                if not pd.isna(
                    existing_purchase_date
                )
                else date.today()
            ),
            disabled=not in_collection,
            key=(
                key_prefix
                + "purchase_date"
            ),
        )

    with sale_columns[3]:
        purchase_price = st.number_input(
            "Purchase price",
            min_value=0.0,
            value=(
                safe_float(
                    collector_value(
                        selected,
                        "purchase_price",
                    )
                )
                or 0.0
            ),
            step=1.0,
            disabled=not in_collection,
            key=(
                key_prefix
                + "purchase_price"
            ),
        )

    with sale_columns[4]:
        purchase_currency = st.selectbox(
            "Purchase currency",
            (
                "USD",
                "JPY",
                "GBP",
                "EUR",
                "CAD",
                "AUD",
                "HKD",
            ),
            index=(
                (
                    "USD",
                    "JPY",
                    "GBP",
                    "EUR",
                    "CAD",
                    "AUD",
                    "HKD",
                ).index(
                    clean_text(
                        collector_value(
                            selected,
                            "purchase_currency",
                        )
                    )
                    or (
                        selected[
                            "currency_display"
                        ]
                        if selected[
                            "currency_display"
                        ]
                        in {
                            "USD",
                            "JPY",
                            "GBP",
                            "EUR",
                            "CAD",
                            "AUD",
                            "HKD",
                        }
                        else "USD"
                    )
                )
            ),
            disabled=not in_collection,
            key=(
                key_prefix
                + "purchase_currency"
            ),
        )

    if lot_mode:
        st.subheader("Edition and completeness")
        st.caption(
            "A mixed lot has no single obi, booklet, poster, or sleeve."
        )
        manual_bulk_lot = "Yes"
        manual_obi = "Automatic / unset"
        manual_insert = "Automatic / unset"
        manual_poster = "Automatic / unset"
        manual_rental = "Automatic / unset"
        manual_sticker = "Automatic / unset"
        manual_sealed = "Automatic / unset"
    elif paper_mode:
        st.subheader("Edition and completeness")
        st.caption("A photo, print, or magazine has no obi, booklet, or poster.")
        manual_bulk_lot = "No" if is_lot else "Automatic / unset"
        manual_obi = "No"
        manual_insert = "No"
        manual_poster = "No"
        manual_rental = "No"
        manual_sticker = "No"
        manual_sealed = "No"
    else:
        st.subheader(
            "Edition and completeness"
        )
        catalog_note = clean_text(
            selected.get("catalog_completeness")
        )
        if catalog_note and profile["kind"] != "lp":
            st.caption(catalog_note)

        edition_media = clean_text(manual_media_type)
        if edition_media in {"", "Automatic / unset"}:
            edition_media = clean_text(media_automatic)
        cassette_copy = _is_cassette(edition_media)
        manual_bulk_lot = "No" if is_lot else "Automatic / unset"
        poster_reference = clean_text(selected.get("catalog_poster"))
        poster_manual = collector_value(selected, "manual_poster_present")
        resolved_region = clean_text(manual_region)
        if resolved_region in {"", "Automatic / unset"}:
            resolved_region = clean_text(region_automatic)
        japan_market = obi_for_region(resolved_region)
        show_obi = profile.get("show_obi") == "yes" and japan_market
        show_poster = profile.get("show_poster") == "yes"
        if profile["kind"] == "ep" and (
            poster_reference == "included" or as_boolean(poster_manual)
        ):
            show_poster = True
        part_note = {
            "cd": (
                "A CD has a booklet. It does not have a poster. "
                "Obi is only on a Japanese pressing."
            ),
            "ep": (
                "This 7\" catalog includes a poster. The insert is still the sheet. "
                "Obi is only on a Japanese pressing."
                if show_poster
                else "A 7\" has an insert. Obi is only on a Japanese pressing."
            ),
            "lp": (
                "Complete means this copy still has what the factory included. "
                "Missing the insert means the pressing included one and this copy does not have it. "
                "Insert only means that sheet is here and it is all the factory included. "
                "Poster stays Factory no poster in that case. "
                "Obi is only asked for Japan, and Japan is not automatically Yes — "
                "some factory editions never included an obi. "
                "A sealed copy can still be any of these packs."
            ),
            "cassette": (
                "A cassette has a lyric card. It does not have an obi or a poster."
            ),
        }.get(profile["kind"])
        if part_note:
            st.caption(part_note)
        slots = []
        if show_obi:
            slots.append("obi")
        slots.append("insert")
        if show_poster:
            slots.append("poster")
        slots.append("rental")
        completeness_columns_1 = st.columns(len(slots))
        column_for = dict(zip(slots, completeness_columns_1, strict=True))

        saved_insert_fact = notes_insert_fact(
            collector_value(selected, "manual_completeness_notes")
        )
        insert_current = form_flag(
            selected,
            "manual_insert_present",
            "effective_insert_present",
        )
        if (
            cassette_copy
            and is_missing(collector_value(selected, "manual_insert_present"))
            and is_missing(insert_current)
        ):
            insert_current = True
        insert_options = LP_INSERT_OPTIONS
        if saved_insert_fact == PINUP_INSERT_NOTE:
            insert_choice = "Pin-up is the insert"
        elif saved_insert_fact == INSERT_ONLY_NOTE:
            insert_choice = "Insert only"
        elif saved_insert_fact == MISSING_INSERT_ONLY_NOTE:
            insert_choice = MISSING_INSERT_ONLY
        elif saved_insert_fact == FACTORY_NO_INSERT_NOTE:
            insert_choice = "Factory no insert"
        elif is_missing(insert_current):
            insert_choice = "Automatic / unset"
        elif as_boolean(insert_current):
            insert_choice = "Yes"
        else:
            insert_choice = MISSING_INSERT
        insert_key = automatic_widget_key(
            key_prefix + "manual_insert:" + profile["kind"],
            saved_insert_fact
            or collector_value(selected, "manual_insert_present"),
            insert_choice,
        )
        insert_help = (
            "Yes means the booklet is here. "
            "Missing the insert means this pressing included one and this copy does not. "
            "Factory no insert means this pressing never included a booklet. "
            "A CD does not have a poster."
            if profile["kind"] == "cd"
            else "Yes means the lyric card is here. "
            "Missing the insert means this pressing included one and this copy does not. "
            "Factory no insert means this pressing never included a lyric card. "
            "A cassette does not have an obi or a poster."
            if profile["kind"] == "cassette"
            else "Yes means the sheet or picture sleeve is here. "
            "Missing the insert means this pressing included one and this copy does not. "
            "Insert only / missing insert only / pin-up / factory packs follow the LP rules. "
            "A Japanese copy can also have an obi."
            if profile["kind"] == "ep"
            else "Yes means the insert is here with the other parts. "
            "Missing the insert means the pressing included one and this copy does not — "
            "poster is still answered on its own. "
            "Insert only means that sheet is here and it is all the factory included. "
            "Missing insert only means the pressing was insert-only and this copy lacks "
            "that sheet — poster stays out. "
            "Pin-up is the insert means that pin-up is the sheet. "
            "Factory no insert means this pressing never included one."
            if profile["kind"] == "lp"
            else "Yes means the booklet, lyric sheet, or extra paper is here. "
            "Missing / factory options follow the same rules as an LP insert."
        )

        if show_obi:
            with column_for["obi"]:
                obi_current = form_flag(
                    selected,
                    "manual_obi",
                    "effective_obi",
                )
                if is_missing(obi_current):
                    obi_choice = "Automatic / unset"
                elif as_boolean(obi_current):
                    obi_choice = "Yes"
                else:
                    # Japan can be factory-no-obi; do not collapse to a bare No.
                    obi_choice = MISSING_OBI
                obi_key = automatic_widget_key(
                    key_prefix + "manual_obi:" + profile["kind"],
                    collector_value(selected, "manual_obi"),
                    obi_choice,
                )
                if st.session_state.get(obi_key) == "No":
                    st.session_state[obi_key] = MISSING_OBI
                obi_index = {}
                if obi_key not in st.session_state:
                    obi_index["index"] = LP_OBI_OPTIONS.index(obi_choice)
                manual_obi = st.selectbox(
                    "Obi",
                    LP_OBI_OPTIONS,
                    help=(
                        "The paper strip on a Japanese pressing. "
                        "Japan does not always mean Yes — some factory editions "
                        "never included an obi (Factory no obi). "
                        "Missing the obi means this pressing included one and "
                        "this copy does not. Insert only can still have an obi."
                    ),
                    key=obi_key,
                    **obi_index,
                )
        elif profile.get("show_obi") == "yes" and resolved_region:
            manual_obi = "No"
        elif profile.get("show_obi") != "yes":
            manual_obi = "No"
        else:
            stored_obi = collector_value(selected, "manual_obi")
            if is_missing(stored_obi):
                manual_obi = "Automatic / unset"
            elif as_boolean(stored_obi):
                manual_obi = "Yes"
            else:
                manual_obi = MISSING_OBI

        with column_for["insert"]:
            # Keep the full insert menu after match — never collapse to Yes/No.
            if st.session_state.get(insert_key) == "No":
                st.session_state[insert_key] = MISSING_INSERT
            insert_index = {}
            if insert_key not in st.session_state:
                insert_index["index"] = insert_options.index(insert_choice)
            manual_insert = st.selectbox(
                profile["insert_label"],
                insert_options,
                help=insert_help,
                key=insert_key,
                **insert_index,
            )

        insert_owns_poster = manual_insert in {
            "Pin-up is the insert",
            "Insert only",
            MISSING_INSERT_ONLY,
        }
        if show_poster:
            with column_for["poster"]:
                poster_options = LP_POSTER_OPTIONS
                poster_current = form_flag(
                    selected,
                    "manual_poster_present",
                    "effective_poster_present",
                )
                saved_poster_notes = clean_text(
                    collector_value(selected, "manual_completeness_notes")
                )
                if "Poster only." in saved_poster_notes:
                    poster_choice = "Poster only"
                elif MISSING_POSTER_ONLY_NOTE in saved_poster_notes:
                    poster_choice = MISSING_POSTER_ONLY
                elif "Pin-up is the poster." in saved_poster_notes:
                    poster_choice = "Pin-up is the poster"
                elif "Factory no poster." in saved_poster_notes:
                    poster_choice = FACTORY_NO_POSTER
                elif "Missing the poster." in saved_poster_notes:
                    poster_choice = MISSING_POSTER
                elif (
                    is_missing(poster_manual)
                    and is_missing(poster_current)
                    and poster_reference == "not_included"
                ):
                    poster_choice = FACTORY_NO_POSTER
                elif as_boolean(poster_current):
                    poster_choice = "Yes"
                elif is_missing(poster_current):
                    poster_choice = "Automatic / unset"
                else:
                    poster_choice = MISSING_POSTER
                if insert_owns_poster or factory_no_insert_implies_no_poster(
                    str(manual_insert),
                    str(poster_choice),
                ):
                    poster_choice = FACTORY_NO_POSTER
                poster_key = automatic_widget_key(
                    key_prefix + "manual_poster:" + profile["kind"],
                    "insert-owns" if insert_owns_poster else poster_manual,
                    poster_choice,
                )
                if st.session_state.get(poster_key) == "No":
                    st.session_state[poster_key] = MISSING_POSTER
                session_poster = str(st.session_state.get(poster_key) or poster_choice)
                if insert_owns_poster:
                    st.session_state[poster_key] = FACTORY_NO_POSTER
                    manual_poster = st.selectbox(
                        profile.get("poster_label") or "Poster / pin-up",
                        poster_options,
                        help=(
                            "Insert only, missing insert only, and pin-up as the insert "
                            "have no extra poster. "
                            "The obi is answered on its own."
                        ),
                        key=poster_key,
                        disabled=True,
                    )
                else:
                    if factory_no_insert_implies_no_poster(
                        str(manual_insert),
                        session_poster,
                    ):
                        st.session_state[poster_key] = FACTORY_NO_POSTER
                    poster_index = {}
                    if poster_key not in st.session_state:
                        poster_index["index"] = poster_options.index(
                            poster_choice
                        )
                    manual_poster = st.selectbox(
                        profile.get("poster_label") or "Poster / pin-up",
                        poster_options,
                        help=(
                            "Factory no insert also means factory no poster, unless "
                            "you pick Poster only / pin-up is the poster / Missing "
                            "poster only. Yes means this copy has the poster as well "
                            "as the insert. Missing the poster means this pressing "
                            "included one and this copy does not."
                        ),
                        key=poster_key,
                        **poster_index,
                    )
                # Keep insert factory-no when poster is explicitly poster-only.
                if poster_owns_insert(str(manual_poster)):
                    manual_insert = "Factory no insert"
        else:
            manual_poster = "No"

        with column_for["rental"]:
            rental_current = form_flag(
                selected,
                "manual_rental",
                "effective_rental",
            )
            if (
                cassette_copy
                and is_missing(collector_value(selected, "manual_rental"))
                and is_missing(rental_current)
            ):
                rental_current = False
            manual_rental = tri_state_selectbox(
                "Rental",
                rental_current,
                help=(
                    "A rental copy is a shop rental. It carries its own sticker. "
                    "No rental means no rental sticker."
                ),
                key=automatic_widget_key(
                    key_prefix + "manual_rental",
                    collector_value(selected, "manual_rental"),
                    rental_current,
                ),
            )

        if profile["kind"] == "lp":
            st.caption(
                factory_pack_sentence(
                    obi_label_for_region(manual_obi, resolved_region),
                    manual_insert,
                    manual_poster,
                )
            )

        completeness_columns_2 = st.columns(3)

        rental_choice_value = tri_state_value(manual_rental)
        rental_is_yes = rental_choice_value is True
        rental_is_no = rental_choice_value is False
        with completeness_columns_2[0]:
            sticker_current = form_flag(
                selected,
                "manual_sticker",
                "effective_sticker",
            )
            if rental_is_yes:
                sticker_current = True
            elif rental_is_no:
                sticker_current = False
            sticker_key = automatic_widget_key(
                key_prefix + "manual_sticker",
                None if rental_is_yes or rental_is_no else collector_value(selected, "manual_sticker"),
                sticker_current,
            )
            if rental_is_yes:
                sticker_key += ":rental-yes"
            elif rental_is_no:
                sticker_key += ":rental-no"
            sticker_help = (
                "A rental copy always has the rental sticker."
                if rental_is_yes
                else "No rental means this copy has no rental sticker."
                if rental_is_no
                else "The sticker on a rental copy. A shop copy of this catalog does not have one."
            )
            if rental_is_yes or rental_is_no:
                # A typed sticker does not win. No rental is No sticker.
                st.session_state[sticker_key] = "Yes" if rental_is_yes else "No"
                manual_sticker = st.selectbox(
                    "Rental sticker",
                    TRI_STATE_OPTIONS,
                    key=sticker_key,
                    disabled=True,
                    help=sticker_help,
                )
            else:
                manual_sticker = tri_state_selectbox(
                    "Rental sticker",
                    sticker_current,
                    help=sticker_help,
                    key=sticker_key,
                )

        with completeness_columns_2[1]:
            manual_sealed = tri_state_selectbox(
                "Sealed",
                sealed_current,
                help=(
                    "No unless the listing says this copy is sealed. "
                    "Yes sets the record and the jacket to S."
                ),
                key=sealed_widget_key,
            )

        with completeness_columns_2[2]:
            observed = seller_condition_summary(
                "\n".join(
                    part
                    for part in (
                        clean_text(selected.get("title")),
                        clean_text(selected.get("seller_report_text")),
                    )
                    if part
                )
            )
            plain_condition = clean_text(selected.get("condition_text", ""))
            if plain_condition.casefold() in {"used", "pre-owned", "preowned"}:
                plain_condition = ""
            st.text_input(
                "Observed condition",
                value=observed or plain_condition or "Not available",
                disabled=True,
            )


    action_columns = st.columns([4, 1])
    with action_columns[0]:
        submitted = st.button(
            "Save collector record",
            type="primary",
            width="stretch",
        )
    with action_columns[1]:
        mark_matched = st.button(
            "Mark matched",
            width="stretch",
            disabled=lot_mode
            or clean_text(selected.get("identity_status"))
            in {"filled_auto", "filled_manual"},
            help=(
                "Save this form and file the sale under the media type chosen here. "
                "Discogs does not have to list the release."
            ),
        )

    if not submitted and not mark_matched:
        return

    payload = {
        "manual_media_type":
            save_choice(
                manual_media_type,
                media_automatic,
                manual_already=not is_missing(
                    collector_value(selected, "manual_media_type")
                ),
            ),
        "manual_catalog_number":
            save_text(
                manual_catalog_number,
                catalog_automatic,
                manual_already=not is_missing(
                    collector_value(selected, "manual_catalog_number")
                ),
            ),
        "manual_region":
            save_choice(
                manual_region,
                region_automatic,
                manual_already=not is_missing(
                    collector_value(selected, "manual_region")
                ),
            ),
        "manual_disc_count":
            save_count(
                manual_disc_count,
                disc_automatic,
                manual_already=not is_missing(
                    collector_value(selected, "manual_disc_count")
                ),
            ),
        "manual_pressing_type":
            save_choice(
                manual_pressing_type,
                pressing_type_automatic,
                manual_already=not is_missing(
                    collector_value(selected, "manual_pressing_type")
                ),
            ),
        "manual_pressing_group":
            save_text(
                manual_pressing_group,
                pressing_group_automatic,
                manual_already=not is_missing(
                    collector_value(selected, "manual_pressing_group")
                ),
            ),
        "manual_sale_type":
            save_choice(
                manual_sale_type,
                sale_automatic,
                manual_already=not is_missing(
                    collector_value(selected, "manual_sale_type")
                ),
            ),
        "in_collection":
            bool(in_collection),
        "purchase_date":
            (
                purchase_date
                if in_collection
                else None
            ),
        "purchase_price":
            (
                Decimal(
                    str(purchase_price)
                )
                if in_collection
                else None
            ),
        "purchase_currency":
            (
                purchase_currency
                if in_collection
                else None
            ),
        "manual_bulk_lot": (
            True
            if lot_mode
            else False
            if is_lot
            else (
                None
                if is_missing(collector_value(selected, "manual_bulk_lot"))
                else as_boolean(collector_value(selected, "manual_bulk_lot"))
            )
        ),
        "manual_obi":
            save_flag(
                obi_value_for_region(
                    obi_choice_value(manual_obi),
                    clean_text(manual_region)
                    if clean_text(manual_region) not in {"", "Automatic / unset"}
                    else clean_text(region_automatic),
                ),
                selected.get("effective_obi"),
                manual_already=not is_missing(
                    collector_value(selected, "manual_obi")
                ),
            ),
        "manual_insert_present":
            save_flag(
                (
                    True
                    if manual_insert in {"Yes", "Insert only", "Pin-up is the insert"}
                    else False
                    if manual_insert
                    in {
                        MISSING_INSERT,
                        MISSING_INSERT_ONLY,
                        "No",
                        "Factory no insert",
                    }
                    else tri_state_value(manual_insert)
                ),
                selected.get("effective_insert_present"),
                manual_already=not is_missing(
                    collector_value(selected, "manual_insert_present")
                ),
            ),
        "manual_poster_present":
            save_flag(
                (
                    False
                    if manual_insert in {
                        "Pin-up is the insert",
                        "Insert only",
                        MISSING_INSERT_ONLY,
                    }
                    else poster_choice_value(manual_poster)
                ),
                selected.get("effective_poster_present"),
                manual_already=not is_missing(
                    collector_value(selected, "manual_poster_present")
                ),
            ),
        "manual_rental":
            save_flag(
                tri_state_value(manual_rental),
                selected.get("effective_rental"),
                manual_already=not is_missing(
                    collector_value(selected, "manual_rental")
                ),
            ),
        "manual_sticker":
            (
                True
                if tri_state_value(manual_rental) is True
                else False
                if tri_state_value(manual_rental) is False
                else save_flag(
                    tri_state_value(manual_sticker),
                    selected.get("effective_sticker"),
                    manual_already=not is_missing(
                        collector_value(selected, "manual_sticker")
                    ),
                )
            ),
        "manual_sealed":
            save_flag(
                tri_state_value(manual_sealed),
                selected.get("effective_sealed"),
                manual_already=not is_missing(
                    collector_value(selected, "manual_sealed")
                ),
            ),
        "manual_condition_media":
            save_choice(
                manual_condition_media,
                clean_text(selected.get("effective_condition_media")) or None,
                manual_already=not is_missing(
                    collector_value(selected, "manual_condition_media")
                ),
            ),
        "manual_condition_cover":
            save_choice(
                manual_condition_cover,
                clean_text(selected.get("effective_condition_cover")) or None,
                manual_already=not is_missing(
                    collector_value(selected, "manual_condition_cover")
                ),
            ),
        "manual_importance_score":
            save_count(
                manual_importance_score,
                safe_int(selected.get("effective_importance_score")) or 0,
                manual_already=not is_missing(
                    collector_value(selected, "manual_importance_score")
                ),
            ),
        "manual_verdict":
            save_choice(
                manual_verdict,
                clean_text(selected.get("effective_verdict")) or None,
                manual_already=not is_missing(
                    collector_value(selected, "manual_verdict")
                ),
            ),
        "manual_completeness_notes":
            nullable_text(
                notes_with_lot_mix(
                    edition_values_from_form(
                        insert=str(manual_insert or ""),
                        poster=str(manual_poster or ""),
                        notes=manual_completeness_notes or "",
                    ).get("manual_completeness_notes")
                    or "",
                    lot_mix_counts if mixed_lot else None,
                )
            ),
        "manual_collector_notes":
            nullable_text(
                manual_collector_notes
            ),
    }

    save_started = time.monotonic()
    changed_rows = save_collector_record(
        str(account_context.account_id),
        str(account_context.user_id),
        marketplace,
        listing_id,
        payload,
    )
    log_review_save_timing(
        "save_db_ms",
        ms=int((time.monotonic() - save_started) * 1000),
        identity=identity,
    )

    if changed_rows != 1:
        st.error(
            "Changes were not saved."
        )
        return

    fill = st.session_state.get(_discogs_fill_key(identity)) or {}
    # Discogs/pressing title only — never the raw marketplace listing line.
    pressing_title = clean_text(fill.get("display_title") or fill.get("title")) or None
    matrix_for_toast = (
        clean_text(selected.get("matrix_display"))
        or clean_text(fill.get("matrix_number"))
        or clean_text(manual_catalog_number)
        or clean_text(selected.get("catalog_display"))
        or None
    )
    subject = collector_save_subject(
        marketplace=marketplace,
        media_type=manual_media_type,
        disc_count=manual_disc_count,
        lot_mix=lot_mix_counts if mixed_lot else None,
        catalog=None if matrix_for_toast else (
            clean_text(manual_catalog_number)
            or clean_text(selected.get("catalog_display"))
            or None
        ),
        matrix=matrix_for_toast,
        title=None,
        album_title=pressing_title,
        listing_id=listing_id,
        job_lot=lot_mode,
        seller=selected.get("seller"),
    )
    remember_review_save_patch(
        identity,
        review_progress=PROGRESS_PROCESSED,
        recent_change_display="✓",
        identity_status_display=(
            "Lot"
            if lot_mode
            else ("Filled" if mark_matched else None)
        ),
        media_display=(
            clean_text(manual_media_type)
            if clean_text(manual_media_type)
            not in {"", "Automatic / unset"}
            else None
        ),
        job_lot=True if lot_mode else None,
    )

    if mark_matched:
        marked = mark_listing_matched(
            str(account_context.account_id),
            str(account_context.user_id),
            marketplace,
            listing_id,
        )
        if marked != 1:
            st.error(
                "The form was saved. This sale was not moved to Matched."
            )
            invalidate_review_records()
            st.rerun(scope="app")
            return
        st.session_state[revision_key] = revision + 1
        st.session_state.pop(f"_keep_open:{identity}", None)
        media_label = MEDIA_OPTION_LABELS.get(
            clean_text(manual_media_type),
            clean_text(manual_media_type) or "its format",
        )
        remaining = _remaining_unchecked_after_save(identity)
        moved = _advance_to_neighbor(identity, remaining=remaining)
        if not moved:
            _request_clear_listing_identity()
        notice = (
            f"Matched {subject} under {media_label}. "
            "Discogs was not required."
        )
        if moved == "below":
            notice += " Opened the listing below."
        elif moved == "above":
            notice += " Opened the listing above."
        else:
            notice += " This pile is clear."
        set_notification(notice)
        log_review_save_timing(
            "post_save_rerun",
            identity=identity,
            moved=moved or "none",
            remaining=len(remaining),
        )
        # App rerun applies the Status glyph patch and opens the neighbor row.
        st.rerun(scope="app")
        return

    st.session_state[
        revision_key
    ] = revision + 1
    st.session_state.pop(f"_finish_condition:{identity}", None)
    st.session_state.pop(f"_keep_open:{identity}", None)

    remaining = _remaining_unchecked_after_save(identity)
    moved = _advance_to_neighbor(identity, remaining=remaining)

    notice = f"Saved {subject}."
    if moved == "below":
        notice += " Opened the listing below."
    elif moved == "above":
        notice += " Opened the listing above."
    else:
        notice += " The selected editor was refreshed."
    set_notification(notice)
    log_review_save_timing(
        "post_save_rerun",
        identity=identity,
        moved=moved or "none",
        remaining=len(remaining),
    )

    st.rerun(scope="app")


def render_auction_history(history: pd.DataFrame) -> None:
    """List auctions that recorded 0 bids. They are not sales."""
    st.header("Auction history")
    st.caption(
        "An auction needs at least 1 bid to stay in Listings. "
        "This tab follows the same media chip, so 7\", LP, CD, and Everything "
        "each show their own 0-bid auctions. Cycles on a sale counts these offers."
    )
    if history is None or history.empty:
        st.info("No auctions with 0 bids in this view.")
        return

    chart = auction_outcome_chart(pd.DataFrame(), history)
    if not chart.empty:
        st.bar_chart(
            chart,
            x="Format",
            y=["0-bid auctions"],
            height=220,
        )

    opened = pd.to_datetime(
        history["opening_display"] if "opening_display" in history.columns else None,
        utc=True,
        errors="coerce",
    )
    display = pd.DataFrame(
        {
            "Marketplace": history.get(
                "source_display",
                history.get("marketplace", pd.Series("", index=history.index)),
            ),
            "Listing": history.get("listing_id", pd.Series("", index=history.index)),
            "Title": history.get("title", pd.Series("", index=history.index)),
            "Format": [
                format_chart_bucket(media, job_lot=bool(lot))
                for media, lot in zip(
                    history.get("media_display", pd.Series("", index=history.index)),
                    history["job_lot"].fillna(False)
                    if "job_lot" in history.columns
                    else pd.Series(False, index=history.index),
                    strict=True,
                )
            ],
            "Catalog": history.get(
                "catalog_display",
                pd.Series("", index=history.index),
            ),
            "Opened": opened.map(
                lambda value: "" if pd.isna(value) else value.strftime("%Y-%m-%d")
            ),
            "Bids": [
                0 if pd.isna(value) else int(value)
                for value in history.get(
                    "bid_count_display",
                    pd.Series(0, index=history.index),
                )
            ],
        }
    )
    st.dataframe(
        display,
        hide_index=True,
        width="stretch",
        height=420,
    )


def render_pressing_groups(
    dataframe: pd.DataFrame,
    history: pd.DataFrame | None = None,
) -> None:
    """Aggregate listings with matching matrix identities."""
    groupable = dataframe[
        dataframe[
            "pressing_group_key"
        ].fillna("")
        != ""
    ].copy()

    if groupable.empty:
        st.info(
            "No normalized matrix or catalog identities are available."
        )
        return

    groups = (
        groupable.groupby(
            "pressing_group_key",
            dropna=False,
        )
        .agg(
            Matrix=(
                "pressing_token",
                "first",
            ),
            Artist=(
                "artist_display",
                lambda values: next(
                    (
                        value
                        for value in values
                        if value
                    ),
                    "",
                ),
            ),
            Media=(
                "media_display",
                lambda values: ", ".join(
                    sorted(
                        {
                            value
                            for value in values
                            if value
                        }
                    )
                ),
            ),
            Listings=(
                "listing_id",
                "count",
            ),
            Marketplaces=(
                "marketplace",
                lambda values: ", ".join(
                    sorted(
                        set(values)
                    )
                ),
            ),
            Sellers=(
                "seller",
                lambda values: len(
                    {
                        value
                        for value in values
                        if value
                    }
                ),
            ),
            Minimum_USD=(
                "total_usd",
                "min",
            ),
            Median_USD=(
                "total_usd",
                "median",
            ),
            Maximum_USD=(
                "total_usd",
                "max",
            ),
            In_collection=(
                "in_collection_display",
                "sum",
            ),
            Latest_sale=(
                "closing_display",
                "max",
            ),
        )
        .reset_index()
        .sort_values(
            [
                "Listings",
                "Latest_sale",
            ],
            ascending=[
                False,
                False,
            ],
        )
    )
    if "copy_status" in groupable.columns:
        def _copy_count(values: Any, bucket: str) -> int:
            count = 0
            for value in values:
                text = clean_text(value)
                if bucket == "complete" and text == "Complete":
                    count += 1
                elif bucket == "missing" and text.startswith("Missing"):
                    count += 1
                elif (
                    bucket == "unstated"
                    and text != "Complete"
                    and not text.startswith("Missing")
                    and "not stated" in text.casefold()
                ):
                    count += 1
            return count

        counts = (
            groupable.groupby("pressing_group_key", dropna=False)["copy_status"]
            .agg(
                Complete=lambda values: _copy_count(values, "complete"),
                Missing=lambda values: _copy_count(values, "missing"),
                Not_stated=lambda values: _copy_count(values, "unstated"),
            )
            .reset_index()
        )
        groups = groups.merge(counts, on="pressing_group_key", how="left")
        groups = groups.rename(columns={"Not_stated": "Not stated"})

    groups["Minimum USD"] = groups[
        "Minimum_USD"
    ].map(format_usd)

    groups["Median USD"] = groups[
        "Median_USD"
    ].map(format_usd)

    groups["Maximum USD"] = groups[
        "Maximum_USD"
    ].map(format_usd)

    groups["Latest sale"] = groups[
        "Latest_sale"
    ].map(format_datetime)

    group_columns = [
        "Matrix",
        "Artist",
        "Media",
        "Listings",
    ]
    if "Complete" in groups.columns:
        group_columns.extend(["Complete", "Missing", "Not stated"])
    group_columns.extend(
        [
            "Marketplaces",
            "Sellers",
            "Minimum USD",
            "Median USD",
            "Maximum USD",
            "In_collection",
            "Latest sale",
        ]
    )
    st.dataframe(
        groups[group_columns],
        hide_index=True,
        width="stretch",
        height=470,
    )

    selector_labels = {
        (
            f"{row.Matrix or 'Unknown matrix'} · "
            f"{row.Artist or 'Unknown artist'} · "
            f"{row.Listings} listings"
        ):
            row.pressing_group_key
        for row in groups.itertuples()
    }

    selected_label = st.selectbox(
        "Choose a pressing group",
        tuple(
            selector_labels.keys()
        ),
    )

    selected_key = selector_labels[
        selected_label
    ]

    selected_rows = groupable[
        groupable[
            "pressing_group_key"
        ]
        == selected_key
    ].copy()

    metric_columns = st.columns(5)

    metric_columns[0].metric(
        "Listings",
        len(selected_rows),
    )

    metric_columns[1].metric(
        "Sellers",
        selected_rows[
            "seller"
        ]
        .replace("", pd.NA)
        .nunique(),
    )

    metric_columns[2].metric(
        "Minimum USD",
        format_usd(
            selected_rows[
                "total_usd"
            ].min()
        ),
    )

    metric_columns[3].metric(
        "Median USD",
        format_usd(
            selected_rows[
                "total_usd"
            ].median()
        ),
    )

    metric_columns[4].metric(
        "Maximum USD",
        format_usd(
            selected_rows[
                "total_usd"
            ].max()
        ),
    )

    trend = selected_rows[
        [
            "closing_display",
            "total_usd",
        ]
    ].dropna()

    if len(trend) >= 2:
        trend = (
            trend.sort_values(
                "closing_display"
            )
            .set_index(
                "closing_display"
            )
        )

        st.line_chart(
            trend,
            y="total_usd",
            x_label="Closing date",
            y_label="Total price USD",
        )

    if history is not None and not history.empty and "pressing_group_key" in history.columns:
        unsold = history.loc[
            history["pressing_group_key"].fillna("").eq(selected_key)
        ]
        if not unsold.empty:
            st.caption(
                f"{format_count(len(unsold))} auctions with 0 bids for this pressing "
                "are on the History tab. Cycles on the sale counts those offers."
            )

    render_listing_table(
        selected_rows,
        key=(
            "pressing-group:"
            + selected_key
        ),
    )


def coverage_count(
    dataframe: pd.DataFrame,
    column_name: str,
) -> int:
    """Count populated values in a prepared column."""
    if column_name not in dataframe.columns:
        return 0

    series = dataframe[
        column_name
    ]

    if pd.api.types.is_datetime64_any_dtype(
        series
    ):
        return int(
            series.notna().sum()
        )

    return int(
        series.replace(
            "",
            pd.NA,
        ).notna().sum()
    )


def _coalesce_duplicate_named_column(
    dataframe: pd.DataFrame,
    column_name: str,
) -> pd.Series:
    """Return one Series even when a column label is duplicated."""
    selected = dataframe.loc[:, column_name]

    if isinstance(selected, pd.DataFrame):
        return (
            selected
            .bfill(axis=1)
            .iloc[:, 0]
        )

    return selected


def render_update_status(
    dataframe: pd.DataFrame,
) -> None:
    """Render database coverage and recent-review status."""
    coverage_rows = []

    for marketplace, group in dataframe.groupby(
        "marketplace"
    ):
        coverage_rows.append(
            {
                "marketplace":
                    marketplace,
                "rows":
                    len(group),
                "opening dates":
                    coverage_count(
                        group,
                        "opening_display",
                    ),
                "closing dates":
                    coverage_count(
                        group,
                        "closing_display",
                    ),
                "starting bids":
                    coverage_count(
                        group,
                        "starting_local",
                    ),
                "hammer prices":
                    coverage_count(
                        group,
                        "hammer_local",
                    ),
                "totals with tax":
                    coverage_count(
                        group,
                        "total_local",
                    ),
                "USD totals":
                    coverage_count(
                        group,
                        "total_usd",
                    ),
                "matrix/catalog":
                    coverage_count(
                        group,
                        "catalog_display",
                    ),
                "pressing groups":
                    group[
                        "pressing_group_key"
                    ]
                    .replace(
                        "",
                        pd.NA,
                    )
                    .nunique(),
                "in collection":
                    int(
                        group[
                            "in_collection_display"
                        ].sum()
                    ),
            }
        )

    st.subheader(
        "Available data"
    )

    st.dataframe(
        pd.DataFrame(
            coverage_rows
        ),
        hide_index=True,
        width="stretch",
    )

    st.subheader(
        "Listing details"
    )

    detail_status = (
        dataframe.assign(
            detail_status=(
                dataframe[
                    "detail_status_display"
                ]
                .replace(
                    "",
                    "not available",
                )
            )
        )
        .groupby(
            [
                "marketplace",
                "detail_status",
            ]
        )
        .size()
        .rename(
            "rows"
        )
        .reset_index()
    )

    st.dataframe(
        detail_status,
        hide_index=True,
        width="stretch",
    )

    updated_column = next(
        (
            candidate
            for candidate in (
                "collector_updated_at",
                "collector_updated_at",
                "updated_at",
            )
            if candidate in dataframe.columns
        ),
        None,
    )

    if updated_column:
        recent = dataframe.copy()

        recent[
            "_updated_sort"
        ] = pd.to_datetime(
            _coalesce_duplicate_named_column(recent, updated_column),
            errors="coerce",
            utc=True,
        )

        recent = (
            recent.dropna(
                subset=[
                    "_updated_sort"
                ]
            )
            .sort_values(
                "_updated_sort",
                ascending=False,
            )
            .head(25)
        )

        if not recent.empty:
            st.subheader(
                "Recently updated listings"
            )

            recent_display = pd.DataFrame(
                {
                    "Updated":
                        recent[
                            "_updated_sort"
                        ].map(
                            format_datetime
                        ),
                    "Marketplace":
                        recent[
                            "marketplace"
                        ],
                    "Listing ID":
                        recent[
                            "listing_id"
                        ],
                    "Title":
                        recent[
                            "title"
                        ],
                    "Matrix":
                        recent[
                            "pressing_token"
                        ],
                    "Verdict":
                        recent[
                            "verdict_display"
                        ],
                    "In collection":
                        recent[
                            "in_collection_display"
                        ].map(
                            {
                                True: "Yes",
                                False: "No",
                            }
                        ),
                }
            )

            st.dataframe(
                recent_display,
                hide_index=True,
                width="stretch",
            )


render_pending_notification()

st.title(
    "🔎 Review marketplace sales"
)

st.caption(
    "Find a sale, then open it to check the price, the pressing, and your notes."
)

render_media_group_pills()

st.session_state[
    LIVE_REVIEW_RENDERED_AT_KEY
] = time.monotonic()

rerun_review_while_refresh_active(
    str(
        ACCOUNT_CONTEXT.account_id
    )
)

try:
    records = apply_review_save_patches(
        load_records(str(ACCOUNT_CONTEXT.account_id))
    )
except Exception as error:
    st.error(
        f"Could not load marketplace listings: {error}"
    )
    st.stop()

filtered_records, page_size_text, queue_records, history_records = (
    apply_filters(
        records
    )
)
records = sales_without_no_bid_auctions(records)

page_size = int(
    page_size_text
)

st.session_state[
    "_page_size"
] = page_size

previous_pile = [
    str(item)
    for item in st.session_state.get("_review_pile_identities") or []
]
identity_queue_now = st.session_state.get(
    FILTER_WIDGET_KEYS["identity"],
    IDENTITY_QUEUE_ALL,
) or IDENTITY_QUEUE_ALL
filtered_records, kept_identities = rows_kept_after_search(
    filtered_records,
    queue_records,
    previous_identities=previous_pile,
    selected_identity=_current_listing_identity(),
    pinned={
        str(item)
        for item in st.session_state.get("_unmatched_kept_identities") or []
    },
    identity_queue=identity_queue_now,
)
st.session_state["_unmatched_kept_identities"] = sorted(kept_identities)
visible_identities = (
    _listing_identity_series(filtered_records).astype(str).tolist()
    if not filtered_records.empty
    else []
)
visible_now = set(visible_identities)
selected_now = _current_listing_identity()
if (
    selected_now
    and selected_now not in visible_now
    and not st.session_state.get(f"_keep_open:{selected_now}")
):
    moved_off = ""
    if previous_pile:
        moved_off = _advance_to_neighbor(selected_now, remaining=visible_now)
    if not moved_off and visible_identities:
        page_now = int(st.session_state.get("_listing_page") or 1)
        start = max(0, (page_now - 1) * page_size)
        slot = min(start, len(visible_identities) - 1)
        _set_listing_identity(
            visible_identities[slot],
            synchronize_jump=True,
        )
        st.session_state["_focus_saved_listing_page"] = True
        _increment_table_selection_revision()
st.session_state["_review_pile_identities"] = visible_identities
progress_cols = [
    column
    for column in ("marketplace", "listing_id", "recent_change_display")
    if column in filtered_records.columns
]
st.session_state["_review_pile_progress_frame"] = (
    filtered_records.loc[:, progress_cols].copy()
    if len(progress_cols) == 3
    else None
)

if st.session_state.pop("_focus_saved_listing_page", False):
    focus_identity = _current_listing_identity()
    focus_position = (
        _listing_position(filtered_records, focus_identity)
        if focus_identity
        else None
    )
    if focus_position is not None:
        st.session_state["_listing_page"] = focus_position // page_size + 1

render_listing_jump(
    filtered_records,
    page_size,
    open_records=records,
)

page_count = max(
    1,
    (
        len(filtered_records)
        + page_size
        - 1
    )
    // page_size,
)

page_number = int(
    st.session_state.get(
        "_listing_page",
        1,
    )
)

page_number = max(
    1,
    min(
        page_number,
        page_count,
    ),
)

st.session_state[
    "_listing_page"
] = page_number

render_dataset_overview(
    records,
    filtered_records,
    media_group=st.session_state.get(
        FILTER_WIDGET_KEYS["media_group"],
        MEDIA_GROUP_ALL_MUSIC,
    )
    or MEDIA_GROUP_ALL_MUSIC,
    queue=queue_records,
    history=history_records,
)

render_metrics(
    filtered_records,
    page_number,
    page_count,
    parked_lots=int(
        records["job_lot"].fillna(False).astype(bool).sum()
    )
    if "job_lot" in records.columns
    else 0,
    queue=queue_records,
)

def render_recent_updates(dataframe: pd.DataFrame) -> None:
    """Rows whose seller report, identity, or collector record changed this week."""
    st.header("Recent updates")
    st.caption(
        "Seller reports, identity matches, and saved collector records from the last 7 days. "
        "Select a row, then open Listings to grade that copy."
    )
    if (
        dataframe is None
        or dataframe.empty
        or "recent_change_at" not in dataframe.columns
    ):
        st.info("Nothing in this view changed in the last 7 days.")
        return
    stamps = pd.to_datetime(
        dataframe["recent_change_at"],
        utc=True,
        errors="coerce",
    )
    recent = dataframe.loc[stamps.notna()].copy()
    if recent.empty:
        st.info("Nothing in this view changed in the last 7 days.")
        return
    recent["_recent_at"] = pd.to_datetime(
        recent["recent_change_at"],
        utc=True,
        errors="coerce",
    )
    recent = recent.sort_values("_recent_at", ascending=False)
    now = pd.Timestamp.now(tz="America/New_York")
    local = recent["_recent_at"].dt.tz_convert("America/New_York")
    today_count = int((local.dt.date == now.date()).sum())
    st.caption(f"{today_count} today. {len(recent)} in the last 7 days.")
    render_listing_table(
        recent.drop(columns=["_recent_at"]),
        key="recent-updates",
        show_changed=True,
    )


REVIEW_TAB_OPTIONS = (
    "Listings",
    "Recent",
    "History",
    "Pressing groups",
    "Data status",
    "Insights",
)
REVIEW_TAB_KEY = "_review_main_tab"
# Eager st.tabs run every body on cold load. One section at a time.
active_review_tab = st.radio(
    "Review section",
    REVIEW_TAB_OPTIONS,
    horizontal=True,
    key=REVIEW_TAB_KEY,
    label_visibility="collapsed",
)

if active_review_tab == "Listings":
    st.header(
        "Search results"
    )

    if filtered_records.empty:
        selected_queue = st.session_state.get(
            FILTER_WIDGET_KEYS["identity"],
            IDENTITY_QUEUE_ALL,
        ) or IDENTITY_QUEUE_ALL
        if selected_queue != IDENTITY_QUEUE_ALL:
            st.warning(
                f"No listings in the {selected_queue} pile for this view."
            )
        else:
            st.warning(
                "No listings match the current filters."
            )
    else:
        render_export_toolbar(
            filtered_records,
            records,
        )
        # Pagination + AgGrid + editor stay in one fragment so a row click
        # does not rebuild the sidebar / load_records path. Save still
        # uses scope="app" so Status ✓ patches paint on the table.
        _render_listings_workspace(
            filtered_records,
            records,
            ACCOUNT_CONTEXT,
            page_size=page_size,
            page_count=page_count,
        )

elif active_review_tab == "Recent":
    render_recent_updates(filtered_records)

elif active_review_tab == "History":
    render_auction_history(history_records)

elif active_review_tab == "Pressing groups":
    st.header(
        "Equivalent pressing comparison"
    )

    st.caption(
        "Listings are grouped using pressing-group details, catalog/matrix number, artist, and media type."
    )

    render_pressing_groups(
        filtered_records,
        history_records,
    )

elif active_review_tab == "Data status":
    st.header(
        "Data status"
    )

    render_update_status(
        records
    )

elif active_review_tab == "Insights":
    # collector-analytics-editor:start
    st.header(
        "Collection insights"
    )

    st.caption(
        "Assign exact pressings, record expected and observed components, normalize condition, note bidder-data limitations, and review collection insights."
    )

    if ACCOUNT_CONTEXT.is_system_admin:
        render_collector_analytics_editor(
            get_engine(),
            records,
            st.session_state.get(
                SELECTED_LISTING_KEY
            ),
        )
    else:
        st.info(
            "Collection analytics editing is temporarily restricted "
            "to system administrators until its Phase D account-owned "
            "write path is migrated."
        )
    # collector-analytics-editor:end
