"""Streamlit page for user-triggered marketplace refreshes."""

from __future__ import annotations

import os
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import streamlit as st


REPOSITORY_ROOT = Path(
    __file__
).resolve().parents[2]

if str(
    REPOSITORY_ROOT
) not in sys.path:
    sys.path.insert(
        0,
        str(
            REPOSITORY_ROOT
        ),
    )


import pandas as pd  # noqa: E402

from auction_etl.auth.context import AccountContext  # noqa: E402
from auction_etl.reporting.ingestion_activity import (  # noqa: E402
    LOCAL_ZONE,
    MARKETPLACES,
    WINDOW_THIS_RUN,
    WINDOWS,
    filter_catalog_additions,
    ingestion_day_chart,
    load_recent_catalog_additions,
    week_counts,
)
from auction_etl.auth.streamlit_auth import (  # noqa: E402
    render_account_menu,
    require_authenticated_account,
)
from auction_etl.services.local_refresh_dispatch import (  # noqa: E402
    enqueue_refresh_via_local_worker,
)
from auction_etl.services.refresh_progress_copy import (  # noqa: E402
    marketplace_card_captions,
    show_processed_metric,
    show_record_processing_bar,
)
from auction_etl.services.refresh_jobs import (  # noqa: E402
    build_refresh_engine,
    coordination_schema_ready,
    get_latest_refresh_job,
    refresh_job_to_ui_status,
)

DATABASE_URL = os.environ.get(
    "DATABASE_URL",
    (
        "postgresql://auction:auction@"
        "127.0.0.1:5544/auction_warehouse"
    ),
)
PLANNED_SOURCES = (
    "ebay",
    "gripsweat",
    "yahoo_auction",
    "yahoo_fleamarket",
    "buyee",
)
from app.navigation import render_navigation


RUNNING_STATES = {
    "queued",
    "running",
}

SOURCE_ICONS = {
    "waiting": "⚪",
    "running": "🔵",
    "observed": "🟡",
    "unavailable": "⚠️",
    "awaiting_handoff": "📦",
    "authentication_required": "🔐",
    "done": "✅",
    "skipped": "⏭️",
    "rate_limited": "🟠",
    "failed": "❌",
    "not_run": "⚪",
    "interrupted": "⏹️",
    "unknown": "❔",
}

SOURCE_LABELS = {
    "ebay": "eBay",
    "gripsweat": "Gripsweat",
    "yahoo_auction": "Yahoo Auctions",
    "yahoo_fleamarket": "Yahoo フリマ",
    "buyee": "Buyee",
}


def parse_timestamp(
    value: Any,
) -> datetime | None:
    """Parse one persisted ISO timestamp."""

    if not value:
        return None

    try:
        return datetime.fromisoformat(
            str(
                value
            )
        )
    except ValueError:
        return None


def format_timestamp(
    value: Any,
) -> str:
    """Format a persisted ISO timestamp in local time."""

    parsed = parse_timestamp(
        value
    )

    if parsed is None:
        return (
            str(
                value
            )
            if value
            else "—"
        )

    return parsed.astimezone().strftime(
        "%Y-%m-%d %H:%M:%S"
    )


def format_duration(
    started_at: Any,
    finished_at: Any,
) -> str:
    """Format elapsed refresh time for normal users."""

    started = parse_timestamp(
        started_at
    )

    finished = parse_timestamp(
        finished_at
    )

    if (
        started is None
        or finished is None
    ):
        return "—"

    total_seconds = max(
        0,
        int(
            (
                finished
                - started
            ).total_seconds()
        ),
    )

    hours, remainder = divmod(
        total_seconds,
        3600,
    )

    minutes, seconds = divmod(
        remainder,
        60,
    )

    if hours:
        return (
            f"{hours}h "
            f"{minutes}m "
            f"{seconds}s"
        )

    if minutes:
        return (
            f"{minutes}m "
            f"{seconds}s"
        )

    return f"{seconds}s"



def source_state_label(
    source_state: str,
    overall_state: str,
) -> str:
    "Return concise product copy for one marketplace state."

    if source_state == "waiting":
        return "Waiting"

    if source_state == "running":
        return "Refreshing"

    if source_state == "done":
        return "Complete"

    if source_state == "failed":
        return "Failed"

    if source_state == "unavailable":
        return "Unavailable"

    if source_state == "rate_limited":
        return "Rate limited"

    if source_state == "awaiting_handoff":
        return "Awaiting external handoff"

    if source_state == "authentication_required":
        return "Sign in needed"

    if source_state == "not_run":
        return "Not run"

    if source_state == "interrupted":
        return "Interrupted"

    if source_state == "observed":
        if overall_state == "failed":
            return "Reached before failure"

        return "Processing"

    if source_state == "unknown":
        return "Status unavailable"

    return source_state.replace(
        "_",
        " ",
    ).title()


def durable_source_states(
    status: dict[str, Any] | None,
) -> dict[str, str]:
    """Return canonical customer-facing marketplace states."""

    result = {
        source: "waiting"
        for source in PLANNED_SOURCES
    }

    if not status:
        return result

    allowed = {
        "waiting",
        "running",
        "observed",
        "unavailable",
        "awaiting_handoff",
        "authentication_required",
        "done",
        "skipped",
        "rate_limited",
        "failed",
        "not_run",
        "interrupted",
        "unknown",
    }

    for state_key in (
        "source_states",
        "marketplace_states",
    ):
        raw_states = status.get(
            state_key
        )

        if not isinstance(
            raw_states,
            dict,
        ):
            continue

        for source in PLANNED_SOURCES:
            raw_state = raw_states.get(
                source
            )

            if raw_state is None:
                continue

            state = str(
                raw_state
            ).casefold()

            if state in allowed:
                result[source] = state

    raw_rows = status.get(
        "marketplaces"
    )

    if not isinstance(
        raw_rows,
        list,
    ):
        summary = status.get(
            "summary"
        )

        if isinstance(
            summary,
            dict,
        ):
            candidate = summary.get(
                "marketplaces"
            )

            if isinstance(
                candidate,
                list,
            ):
                raw_rows = candidate

    if not isinstance(
        raw_rows,
        list,
    ):
        return result

    for raw_row in raw_rows:
        if not isinstance(
            raw_row,
            dict,
        ):
            continue

        source = str(
            raw_row.get(
                "marketplace",
                "",
            )
            or ""
        ).casefold()

        if source not in result:
            continue

        if result[source] != "waiting":
            continue

        raw_state = raw_row.get(
            "state"
        )

        if raw_state is None:
            continue

        state = str(
            raw_state
        ).casefold()

        if state == "skipped":
            context = (
                str(
                    raw_row.get(
                        "message",
                        "",
                    )
                    or ""
                )
                + "\n"
                + str(
                    raw_row.get(
                        "error",
                        "",
                    )
                    or ""
                )
            ).casefold()

            not_run_markers = (
                "refresh was interrupted",
                "runner stopped",
                "not reached",
                "cancelled before execution",
                "canceled before execution",
            )

            if any(
                marker in context
                for marker in not_run_markers
            ):
                state = "not_run"
            else:
                state = "unavailable"

        if state in allowed:
            result[source] = state

    return result



def marketplace_summary(
    status: dict[str, Any] | None,
) -> dict[str, dict[str, Any]]:
    """Return normalized durable marketplace details."""
    if not status:
        return {}

    raw_summary = status.get(
        "summary",
        {},
    )

    if not isinstance(
        raw_summary,
        dict,
    ):
        return {}

    raw_marketplaces = raw_summary.get(
        "marketplaces",
        {},
    )

    if not isinstance(
        raw_marketplaces,
        dict,
    ):
        return {}

    return {
        str(marketplace).casefold(): details
        for marketplace, details
        in raw_marketplaces.items()
        if isinstance(
            details,
            dict,
        )
    }


def source_record_counts(
    details: dict[str, Any],
    source_state: str,
) -> tuple[int, int]:
    """Return processed and newly found records."""
    new_records = max(
        0,
        int(
            details.get(
                "newly_ingested",
                0,
            )
            or 0
        ),
    )

    detail_scraped = max(
        0,
        int(
            details.get(
                "detail_scraped",
                0,
            )
            or 0
        ),
    )

    if source_state == "done":
        processed = new_records
    else:
        processed = min(
            detail_scraped,
            new_records,
        )

    return (
        processed,
        new_records,
    )


def ingestion_record_counts(
    status: dict[str, Any] | None,
) -> tuple[int, int]:
    """Return total processed and total newly found records."""
    source_states = durable_source_states(
        status
    )
    summary = marketplace_summary(
        status
    )

    processed_total = 0
    new_total = 0

    for source in PLANNED_SOURCES:
        processed, new_records = (
            source_record_counts(
                summary.get(
                    source,
                    {},
                ),
                source_states.get(
                    source,
                    "waiting",
                ),
            )
        )

        processed_total += processed
        new_total += new_records

    return (
        processed_total,
        new_total,
    )



def marketplace_stage_counts(
    status: dict[str, Any] | None,
) -> tuple[int, int, int, int, int, int, int]:
    "Return completed, failed, unavailable, rate-limited, not-run, interrupted, total."

    states = durable_source_states(
        status
    )

    completed = sum(
        states.get(
            source
        ) == "done"
        for source in PLANNED_SOURCES
    )

    failed = sum(
        states.get(
            source
        ) == "failed"
        for source in PLANNED_SOURCES
    )

    unavailable = sum(
        states.get(
            source
        ) == "unavailable"
        for source in PLANNED_SOURCES
    )

    rate_limited = sum(
        states.get(
            source
        ) == "rate_limited"
        for source in PLANNED_SOURCES
    )

    not_run = sum(
        states.get(
            source
        ) == "not_run"
        for source in PLANNED_SOURCES
    )

    interrupted = sum(
        states.get(
            source
        ) == "interrupted"
        for source in PLANNED_SOURCES
    )

    return (
        completed,
        failed,
        unavailable,
        rate_limited,
        not_run,
        interrupted,
        len(
            PLANNED_SOURCES
        ),
    )


def render_source_progress(
    status: dict[str, Any] | None,
) -> None:
    """Render record-oriented progress for every marketplace."""
    source_states = durable_source_states(
        status
    )
    summary = marketplace_summary(
        status
    )

    processed_total, new_total = (
        ingestion_record_counts(
            status
        )
    )

    if show_processed_metric(
        new_records=new_total
    ):
        metric_columns = st.columns(
            2
        )

        with metric_columns[0]:
            st.metric(
                "New records found",
                f"{new_total:,}",
            )

        with metric_columns[1]:
            st.metric(
                "Processed",
                f"{processed_total:,} / {new_total:,}",
            )
    else:
        st.metric(
            "New records found",
            f"{new_total:,}",
        )

    columns = st.columns(
        len(
            PLANNED_SOURCES
        )
    )

    for column, source in zip(
        columns,
        PLANNED_SOURCES,
        strict=True,
    ):
        raw_state = source_states.get(
            source
        )

        state = (
            str(
                raw_state
            ).casefold()
            if raw_state is not None
            else (
                "waiting"
                if status is None
                else "unknown"
            )
        )

        icon = SOURCE_ICONS.get(
            state,
            "⚪",
        )

        details = summary.get(
            source,
            {},
        )

        processed, new_records = (
            source_record_counts(
                details,
                state,
            )
        )

        reason = str(
            details.get(
                "message"
            )
            or details.get(
                "error"
            )
            or ""
        ).strip()

        with column:
            st.markdown(
                "### "
                + icon
                + " "
                + SOURCE_LABELS.get(
                    source,
                    source,
                )
            )

            st.markdown(
                f"**{new_records:,} new**"
            )

            for caption in marketplace_card_captions(
                state=state,
                processed=processed,
                new_records=new_records,
                reason=reason,
            ):
                st.caption(
                    caption
                )

    identity = (status or {}).get("identity_fill") or {}
    identity_caption = str(identity.get("caption") or "").strip()
    if identity_caption:
        st.caption(identity_caption)


def failed_sources(
    status: dict[str, Any],
) -> list[str]:
    """Return marketplace names currently marked failed."""

    source_states = durable_source_states(
        status
    )

    return [
        source
        for source in PLANNED_SOURCES
        if source_states.get(
            source
        ) == "failed"
    ]


def unavailable_sources(
    status: dict[str, Any],
) -> list[str]:
    """Return marketplaces unavailable during this refresh."""

    source_states = durable_source_states(
        status
    )

    return [
        source
        for source in PLANNED_SOURCES
        if source_states.get(
            source
        ) == "unavailable"
    ]


def rate_limited_sources(
    status: dict[str, Any],
) -> list[str]:
    """Return marketplaces that soft-stopped on host rate limits."""

    source_states = durable_source_states(
        status
    )

    return [
        source
        for source in PLANNED_SOURCES
        if source_states.get(
            source
        ) == "rate_limited"
    ]


def awaiting_handoff_sources(
    status: dict[str, Any],
) -> list[str]:
    """Return marketplaces idle pending an external handoff."""

    source_states = durable_source_states(
        status
    )

    return [
        source
        for source in PLANNED_SOURCES
        if source_states.get(
            source
        ) == "awaiting_handoff"
    ]


def authentication_required_sources(
    status: dict[str, Any],
) -> list[str]:
    """Return marketplaces that need operator authentication."""

    source_states = durable_source_states(
        status
    )

    return [
        source
        for source in PLANNED_SOURCES
        if source_states.get(
            source
        ) == "authentication_required"
    ]


def all_sources_done(
    status: dict[str, Any],
) -> bool:
    """Return whether every marketplace completed successfully."""

    source_states = durable_source_states(
        status
    )

    return all(
        source_states.get(
            source
        ) == "done"
        for source in PLANNED_SOURCES
    )


def render_technical_details(
    status: dict[str, Any],
) -> None:
    """Keep troubleshooting information secondary to product status."""

    with st.expander(
        "Advanced technical details",
        expanded=False,
    ):
        st.caption(
            "Troubleshooting information. Most users can ignore this section."
        )

        run_details_tab, log_output_tab = st.tabs(
            (
                "Run details",
                "Log output",
            )
        )

        job_id = str(
            status.get(
                "job_id",
                "",
            )
            or ""
        )

        state = str(
            status.get(
                "status",
                "",
            )
            or ""
        )

        phase = str(
            status.get(
                "phase",
                "",
            )
            or ""
        )

        stage = str(
            status.get(
                "stage",
                "",
            )
            or ""
        )

        return_code = status.get(
            "return_code"
        )

        log_path_value = status.get(
            "log_path"
        )

        with run_details_tab:
            detail_columns = st.columns(
                2
            )

            with detail_columns[0]:
                st.caption(
                    "Refresh ID"
                )
                st.write(
                    job_id
                    or "—"
                )

                st.caption(
                    "State"
                )
                st.write(
                    state.replace(
                        "_",
                        " ",
                    ).title()
                    or "—"
                )

                st.caption(
                    "Stage"
                )
                st.write(
                    stage.replace(
                        "_",
                        " ",
                    ).title()
                    or "—"
                )

            with detail_columns[1]:
                st.caption(
                    "Phase"
                )
                st.write(
                    phase
                    or "—"
                )

                st.caption(
                    "Return code"
                )
                st.write(
                    str(
                        return_code
                    )
                    if return_code is not None
                    else "—"
                )

                st.caption(
                    "Log file"
                )
                st.write(
                    str(
                        log_path_value
                    )
                    if log_path_value
                    else "—"
                )

        with log_output_tab:
            durable_diagnostics: list[str] = []

            job_error = str(
                status.get(
                    "error"
                )
                or ""
            ).strip()

            if job_error:
                durable_diagnostics.append(
                    "JOB\n"
                    + job_error
                )

            technical_summary = marketplace_summary(
                status
            )

            for source in PLANNED_SOURCES:
                details = technical_summary.get(
                    source,
                    {},
                )

                source_error = str(
                    details.get(
                        "error"
                    )
                    or ""
                ).strip()

                if not source_error:
                    continue

                source_message = str(
                    details.get(
                        "message"
                    )
                    or ""
                ).strip()

                durable_diagnostics.append(
                    (
                        source.upper()
                        + "\n"
                        + (
                            source_message
                            + "\n"
                            if source_message
                            else ""
                        )
                        + source_error
                    ).strip()
                )

            if durable_diagnostics:
                st.caption(
                    "Durable production diagnostics"
                )

                st.code(
                    "\n\n".join(
                        durable_diagnostics
                    ),
                    language="text",
                )

            log_text = tail_log(
                log_path_value,
                line_count=80,
            )

            if log_text:
                st.caption(
                    "Showing the most recent 80 log lines."
                )

                st.code(
                    log_text,
                    language="text",
                )
            else:
                st.caption(
                    "No technical output is available yet."
                )

            if log_path_value:
                log_path = Path(
                    str(
                        log_path_value
                    )
                )

                if log_path.is_file():
                    full_log = log_path.read_text(
                        encoding="utf-8",
                        errors="replace",
                    )

                    st.download_button(
                        "Download full refresh log",
                        data=full_log,
                        file_name=(
                            f"refresh-{job_id or 'latest'}.log"
                        ),
                        mime="text/plain",
                        key=(
                            "refresh-log-download:"
                            f"{job_id or 'latest'}"
                        ),
                    )




def render_status(
    status: dict[str, Any],
) -> None:
    """Render product-facing marketplace refresh status."""
    state = str(
        status.get(
            "status",
            "unknown",
        )
    ).casefold()

    message = str(
        status.get(
            "message",
            "",
        )
        or ""
    )

    processed_records, new_records = (
        ingestion_record_counts(
            status
        )
    )

    st.subheader(
        "Marketplace refresh"
    )

    if state == "completed":
        if all_sources_done(
            status
        ):
            display_phase = "Completed"
        elif (
            rate_limited_sources(
                status
            )
            and not failed_sources(
                status
            )
            and not unavailable_sources(
                status
            )
            and not authentication_required_sources(
                status
            )
        ):
            display_phase = (
                "Completed with rate limits"
            )
        else:
            display_phase = (
                "Completed with issues"
            )
    elif state == "failed":
        display_phase = "Failed"
    elif state in RUNNING_STATES:
        display_phase = "In progress"
    else:
        display_phase = "Status unavailable"

    st.caption(
        f"Latest refresh · {display_phase}"
    )

    (
        completed_stages,
        failed_stages,
        unavailable_stages,
        rate_limited_stages,
        not_run_stages,
        interrupted_stages,
        total_stages,
    ) = marketplace_stage_counts(
        status
    )

    # Count soft rate-limits with completed for the progress bar so a
    # healthy flea cooldown does not look like a 4/5 failure.
    updated_stages = (
        completed_stages
        + rate_limited_stages
    )

    stage_fraction = (
        updated_stages
        / total_stages
        if total_stages
        else 0.0
    )

    stage_percent = round(
        stage_fraction * 100
    )

    stage_parts = [
        (
            f"Marketplaces updated: "
            f"{updated_stages} of {total_stages} "
            f"({stage_percent}%)"
        )
    ]

    if failed_stages:
        stage_parts.append(
            f"{failed_stages} failed"
        )

    if unavailable_stages:
        stage_parts.append(
            f"{unavailable_stages} unavailable"
        )

    if rate_limited_stages:
        stage_parts.append(
            f"{rate_limited_stages} rate limited"
        )

    if not_run_stages:
        stage_parts.append(
            f"{not_run_stages} not run"
        )

    if interrupted_stages:
        stage_parts.append(
            f"{interrupted_stages} interrupted"
        )

    st.progress(
        stage_fraction,
        text=" · ".join(
            stage_parts
        ),
    )

    if new_records > 0:
        progress_fraction = min(
            1.0,
            processed_records
            / new_records,
        )

        if state == "failed":
            progress_text = (
                f"Records processed before stop: "
                f"{processed_records:,} of {new_records:,} "
                "new records"
            )
        elif state in RUNNING_STATES:
            progress_text = (
                f"Record processing: {processed_records:,} "
                f"of {new_records:,} new records found so far"
            )
        else:
            progress_text = (
                f"Record processing: {processed_records:,} "
                f"of {new_records:,} new records"
            )
    elif state in RUNNING_STATES:
        progress_fraction = 0.0
        progress_text = (
            "Looking for new sales…"
        )
    else:
        progress_fraction = 1.0

        if unavailable_sources(
            status
        ):
            progress_text = (
                "Record processing finished with an "
                "unavailable marketplace"
            )
        else:
            progress_text = (
                "Record processing finished"
            )

    if show_record_processing_bar(
        state=state,
        new_records=new_records,
    ):
        st.progress(
            progress_fraction,
            text=progress_text,
        )

    render_source_progress(
        status
    )

    if state in RUNNING_STATES:
        st.info(
            "Marketplace data is refreshing in the background. "
            "You can leave this page and come back later.",
            icon="⏳",
        )

    elif state == "completed":
        unavailable = unavailable_sources(
            status
        )

        if all_sources_done(
            status
        ):
            st.success(
                "Marketplace sales are up to date.",
                icon="✅",
            )

        elif unavailable:
            source_text = ", ".join(
                unavailable
            )

            st.warning(
                "Refresh finished, but "
                f"{source_text} was unavailable. "
                "Only completed marketplaces are up to date.",
                icon="⚠️",
            )

        elif authentication_required_sources(
            status
        ):
            source_text = ", ".join(
                authentication_required_sources(
                    status
                )
            )

            st.warning(
                "Refresh finished, but "
                f"{source_text} needs a signed-in session. "
                "Start refresh again and complete sign-in in the "
                "opened browser window when prompted.",
                icon="🔐",
            )

        elif awaiting_handoff_sources(
            status
        ):
            source_text = ", ".join(
                awaiting_handoff_sources(
                    status
                )
            )

            st.info(
                "Refresh finished. "
                f"{source_text} is awaiting an external handoff.",
                icon="📦",
            )

        elif rate_limited_sources(
            status
        ):
            source_text = ", ".join(
                rate_limited_sources(
                    status
                )
            )

            st.info(
                "Refresh finished. "
                f"{source_text} hit a temporary host rate limit "
                "and will pick up again on the next refresh. "
                "Other marketplaces are up to date.",
                icon="🟠",
            )

        else:
            st.warning(
                "Refresh finished, but not every marketplace "
                "reported successful completion.",
                icon="⚠️",
            )

    elif state == "failed":
        sources = failed_sources(
            status
        )

        failure_stage = str(
            status.get(
                "failure_stage",
                "",
            )
        )

        if sources:
            source_text = ", ".join(
                sources
            )

            st.error(
                "The refresh finished with marketplace failures: "
                f"{source_text}. Review the details before retrying.",
                icon="❌",
            )

        elif failure_stage == "post_processing":
            st.error(
                "Marketplace collection finished, but processing "
                "the refreshed data failed. You can retry when ready.",
                icon="❌",
            )

        elif failure_stage == "verification":
            st.error(
                "Marketplace data was refreshed, but the verification "
                "step did not finish. You can retry when ready.",
                icon="❌",
            )

        elif failure_stage == "finalizing":
            st.error(
                "Marketplace data was refreshed, but the final "
                "processing step did not finish. You can retry when ready.",
                icon="❌",
            )

        elif failure_stage == "starting":
            st.error(
                "The background refresh could not start successfully. "
                "You can retry when ready.",
                icon="❌",
            )

        else:
            st.error(
                "The marketplace refresh did not finish. "
                "You can retry when ready.",
                icon="❌",
            )

        if message:
            st.caption(
                message
            )

    elif message:
        st.info(
            message
        )

    detail_columns = st.columns(
        3
    )

    with detail_columns[0]:
        st.caption(
            "Started"
        )
        st.write(
            format_timestamp(
                status.get(
                    "started_at"
                )
            )
        )

    with detail_columns[1]:
        st.caption(
            "Finished"
        )
        st.write(
            format_timestamp(
                status.get(
                    "finished_at"
                )
            )
        )

    with detail_columns[2]:
        st.caption(
            "Duration"
        )
        st.write(
            format_duration(
                status.get(
                    "started_at"
                ),
                status.get(
                    "finished_at"
                ),
            )
        )

    render_technical_details(
        status
    )


@st.cache_resource
def refresh_engine(
    database_url: str,
):
    """Return the durable refresh coordination engine."""
    return build_refresh_engine(
        database_url
    )


@st.cache_data(ttl=2)
def get_latest_status(
    database_url: str,
    account_id: str,
) -> dict[str, Any] | None:
    """Load the latest account-scoped durable refresh."""
    engine = refresh_engine(
        database_url
    )

    if not coordination_schema_ready(
        engine
    ):
        raise RuntimeError(
            "Durable refresh coordination is not installed "
            "in the configured database."
        )

    job = get_latest_refresh_job(
        engine,
        account_id=account_id,
    )

    if job is None:
        return None

    raw_status = refresh_job_to_ui_status(
        job
    )

    result = dict(
        raw_status
    )

    state = str(
        result.get(
            "state",
            result.get(
                "status",
                "",
            ),
        )
    ).casefold()

    result["status"] = {
        "idle": "idle",
        "queued": "queued",
        "running": "running",
        "success": "completed",
        "succeeded": "completed",
        "completed": "completed",
        "failed": "failed",
        "cancelled": "failed",
        "canceled": "failed",
    }.get(
        state,
        state,
    )

    if not result.get(
        "job_id"
    ):
        identifier = result.get(
            "id"
        )

        if identifier is not None:
            result[
                "job_id"
            ] = str(
                identifier
            )

    return result


def tail_log(
    *args: Any,
    **kwargs: Any,
) -> str:
    """Return durable worker details without relying on local log files."""
    del kwargs

    status = (
        args[0]
        if args
        and isinstance(
            args[0],
            dict,
        )
        else {}
    )

    for key in (
        "log",
        "log_text",
        "worker_log",
        "output",
        "error",
        "message",
    ):
        value = status.get(
            key
        )

        if value:
            return str(
                value
            )

    return ""



def start_refresh(
    account_context: AccountContext,
) -> dict[str, Any] | None:
    """Queue or reuse one durable refresh for this account."""
    try:
        job, created = enqueue_refresh_via_local_worker(
            database_url=DATABASE_URL,
            account_context=account_context,
        )
    except Exception as exc:
        st.error(
            "Could not queue the marketplace refresh. "
            f"{exc}",
            icon="❌",
        )
        return None

    job_id = str(
        job.get(
            "job_id",
            job.get(
                "id",
                "",
            ),
        )
        or ""
    )

    st.session_state[
        "auction_ingest_started_job"
    ] = job_id

    get_latest_status.clear()

    st.toast(
        (
            "Marketplace refresh queued."
            if created
            else
            "A marketplace refresh is already queued or running."
        ),
        icon="🔄",
    )

    result = dict(
        refresh_job_to_ui_status(
            job
        )
    )

    state = str(
        result.get(
            "state",
            result.get(
                "status",
                "",
            ),
        )
    ).casefold()

    result["status"] = {
        "queued": "queued",
        "running": "running",
        "success": "completed",
        "succeeded": "completed",
        "completed": "completed",
        "failed": "failed",
    }.get(
        state,
        state,
    )

    if job_id:
        result[
            "job_id"
        ] = job_id

    return result

st.set_page_config(
    page_title="Refresh Marketplace Sales",
    page_icon="🔄",
    layout="wide",
)
render_navigation(current_page="pages/15_Ingest_New_Auctions.py")


account_context = require_authenticated_account(
    refresh_engine(
        DATABASE_URL
    )
)

def render_ingestion_history(
    account_id: str,
    status: dict[str, Any] | None,
) -> None:
    """Show catalog additions by day, week, and the latest refresh."""
    st.subheader("What came in")
    try:
        additions = load_recent_catalog_additions(
            build_refresh_engine(DATABASE_URL),
            account_id,
        )
    except Exception as exc:
        st.caption(f"Catalog additions could not be loaded. {exc}")
        return

    today = datetime.now(LOCAL_ZONE).date()
    this_week, previous_week = week_counts(additions, today=today)
    chart = ingestion_day_chart(additions, today=today)
    week_columns = st.columns(2)
    week_columns[0].metric("This week", f"{this_week:,}")
    week_columns[1].metric("Previous week", f"{previous_week:,}")
    st.caption("Rows added to the catalog, by day.")
    chart_columns = [
        label
        for label in MARKETPLACES
        if label in chart.columns
    ]
    if not chart_columns:
        chart_columns = [
            column
            for column in chart.columns
            if column != "Day"
        ]
    st.bar_chart(
        chart,
        x="Day",
        y=chart_columns,
        height=220,
    )

    window = st.pills(
        "Ingestion window",
        WINDOWS,
        default=WINDOW_THIS_RUN,
        key="ingestion_activity_window",
    ) or WINDOW_THIS_RUN
    selected = filter_catalog_additions(
        additions,
        window,
        today=today,
        run_start=None if status is None else status.get("started_at"),
        run_end=None if status is None else status.get("finished_at"),
    )
    st.caption(
        f"{len(selected):,} listings in {window.lower()}. "
        "These are rows added to the catalog. "
        "A marketplace card can still count an updated listing "
        "that was already here."
    )
    if selected.empty:
        st.info("No catalog rows in this window.")
        return
    display = pd.DataFrame(
        {
            "Marketplace": selected["marketplace"],
            "Listing": selected["listing_id"],
            "Title": selected["title"].fillna("").map(
                lambda value: str(value)[:120]
            ),
            "Catalog": selected["catalog_number"].fillna(""),
            "Added": selected["created_at"].dt.tz_convert(LOCAL_ZONE).dt.strftime(
                "%Y-%m-%d %H:%M"
            ),
        }
    )
    st.dataframe(
        display,
        hide_index=True,
        width="stretch",
        height=360,
    )


render_account_menu(
    account_context
)
st.title(
    "🔄 Refresh Marketplace Sales"
)
st.page_link(
    "pages/16_Artists_to_Track.py",
    label="🎵 See artists currently being tracked",
    help=(
        "Review the artists and marketplace searches "
        "used by refreshes."
    ),
)

st.caption(
    "Bring in the latest available sales from Yahoo Auctions, "
    "Yahoo フリマ, eBay, and Gripsweat (Buyee is legacy). "
    "The refresh continues in the background."
)

try:
    status = get_latest_status(
        DATABASE_URL,
        str(
            account_context.account_id
        ),
    )
except Exception as exc:
    status = None

    st.error(
        "Could not load durable marketplace refresh status. "
        f"{exc}",
        icon="❌",
    )
is_running = bool(
    status
    and status.get(
        "status"
    )
    in RUNNING_STATES
)

job_id = (
    str(
        status.get(
            "job_id",
            "",
        )
    )
    if status
    else ""
)

session_job_key = (
    "auction_ingest_started_job"
)

if (
    is_running
    and job_id
):
    st.session_state[
        session_job_key
    ] = job_id

session_job_id = str(
    st.session_state.get(
        session_job_key,
        "",
    )
    or ""
)

is_session_job = bool(
    job_id
    and session_job_id
    == job_id
)

show_primary_status = bool(
    status
    and (
        is_running
        or is_session_job
    )
)

button_label = (
    "Marketplace refresh is running…"
    if is_running
    else "Refresh marketplace sales"
)

button_clicked = st.button(
    button_label,
    type="primary",
    use_container_width=True,
    disabled=is_running,
)

if button_clicked:
    started_status = start_refresh(
        account_context
    )

    if started_status is not None:
        st.rerun()

st.divider()

if status is None:
    render_source_progress(
        None
    )

    st.info(
        "Ready when you are. Start a refresh to check "
        "all three marketplaces for new sales.",
        icon="ℹ️",
    )

elif show_primary_status:
    render_status(
        status
    )

else:
    render_source_progress(
        None
    )

    st.info(
        "Ready when you are. Start a refresh to check "
        "all three marketplaces for new sales.",
        icon="ℹ️",
    )

    with st.expander(
        "Previous refresh",
        expanded=False,
    ):
        st.caption(
            "The previous refresh is available for reference."
        )

        render_status(
            status
        )

render_ingestion_history(
    str(account_context.account_id),
    status,
)

if status is not None:
    state = str(
        status.get(
            "status",
            "",
        )
    )

    notification_key = (
        "auction_ingest_last_notification"
    )

    notification_value = (
        f"{job_id}:{state}"
    )

    previous_notification = (
        st.session_state.get(
            notification_key
        )
    )

    if (
        is_session_job
        and state == "completed"
        and all_sources_done(
            status
        )
        and previous_notification
        != notification_value
    ):
        st.toast(
            "Marketplace sales are up to date.",
            icon="✅",
        )

        st.session_state[
            notification_key
        ] = notification_value

    elif (
        is_session_job
        and state == "completed"
        and previous_notification
        != notification_value
    ):
        st.toast(
            "Marketplace refresh finished with warnings.",
            icon="⚠️",
        )

        st.session_state[
            notification_key
        ] = notification_value
    elif (
        is_session_job
        and state == "failed"
        and previous_notification
        != notification_value
    ):
        st.toast(
            "Marketplace refresh stopped before completion.",
            icon="❌",
        )

        st.session_state[
            notification_key
        ] = notification_value

    if state in RUNNING_STATES:
        st.caption(
            "Status updates automatically while the refresh runs."
        )

        time.sleep(
            2
        )

        st.rerun()
