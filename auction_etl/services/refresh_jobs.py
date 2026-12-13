"""Durable PostgreSQL coordination for marketplace refresh jobs."""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.exc import SQLAlchemyError

from auction_etl.services.account_scope import account_transaction
from auction_etl.services.local_warehouse_backup import (
    run_warehouse_backup_best_effort,
)
from auction_etl.services.refresh_job_inputs import (
    StructuredEbayJobInput,
    get_refresh_job_input_from_connection,
    persist_refresh_job_input,
)

_REPO_ROOT = Path(__file__).resolve().parents[2]

MARKETPLACES: tuple[tuple[str, int], ...] = (
    ("buyee", 1),
    ("ebay", 2),
    ("gripsweat", 3),
    ("yahoo_auction", 4),
    ("yahoo_fleamarket", 5),
)

JOB_STATES = frozenset(
    {
        "queued",
        "running",
        "completed",
        "failed",
        "cancelled",
    }
)

MARKETPLACE_STATES = frozenset(
    {
        "waiting",
        "running",
        "done",
        "failed",
        "skipped",
        "rate_limited",
        "authentication_required",
        "awaiting_handoff",
    }
)

# A finished marketplace that does not fail the whole refresh.
COMPLETABLE_MARKETPLACE_STATES = frozenset(
    {
        "done",
        "skipped",
        "rate_limited",
        "authentication_required",
        "awaiting_handoff",
    }
)

ACTIVE_JOB_STATES = frozenset(
    {
        "queued",
        "running",
    }
)

COUNTER_FIELDS = (
    "discovered",
    "already_known",
    "new_count",
    "visible_count",
    "visible_added",
    "detail_scraped",
    "detail_skipped",
    "discovery_pages",
    "consecutive_known_at_stop",
)

_COORDINATION_LOCK_KEY = 6_742_026_081_800_001


class RefreshCoordinationError(RuntimeError):
    """Base error for durable refresh coordination."""


class RefreshCoordinationUnavailable(RefreshCoordinationError):
    """Raised when the durable operational schema is unavailable."""


class RefreshJobNotFound(RefreshCoordinationError):
    """Raised when a refresh job does not exist."""


class RefreshLeaseLost(RefreshCoordinationError):
    """Raised when a worker no longer owns a running refresh job."""


def normalize_database_url(value: str) -> str:
    """Normalize PostgreSQL URLs for SQLAlchemy's Psycopg 3 dialect."""
    database_url = value.strip()

    if not database_url:
        raise ValueError(
            "A PostgreSQL database URL is required."
        )

    if database_url.startswith(
        "postgresql://"
    ):
        return database_url.replace(
            "postgresql://",
            "postgresql+psycopg://",
            1,
        )

    return database_url


def build_refresh_engine(
    database_url: str,
) -> Engine:
    """Create the engine used by durable refresh coordination."""
    return create_engine(
        normalize_database_url(
            database_url
        ),
        pool_pre_ping=True,
        future=True,
    )


def _dictionary(
    row: Mapping[str, Any],
) -> dict[str, Any]:
    """Return a plain dictionary from a SQLAlchemy mapping row."""
    return {
        str(key): value
        for key, value in row.items()
    }


def _job_uuid(
    value: str | uuid.UUID,
) -> uuid.UUID:
    """Return one validated refresh-job UUID."""
    if isinstance(
        value,
        uuid.UUID,
    ):
        return value

    try:
        return uuid.UUID(
            str(value)
        )
    except (
        TypeError,
        ValueError,
        AttributeError,
    ) as exc:
        raise ValueError(
            f"Invalid refresh job UUID: {value!r}"
        ) from exc


def _account_uuid(
    value: str | uuid.UUID,
    *,
    name: str = "account_id",
) -> uuid.UUID:
    """Return one validated account/user UUID."""
    if isinstance(value, uuid.UUID):
        return value

    try:
        return uuid.UUID(str(value))
    except (TypeError, ValueError, AttributeError) as exc:
        raise ValueError(f"Invalid {name}: {value!r}") from exc


def _worker_id(
    value: str,
) -> str:
    """Validate one worker ownership identifier."""
    worker_id = value.strip()

    if not worker_id:
        raise ValueError(
            "worker_id is required."
        )

    if len(worker_id) > 200:
        raise ValueError(
            "worker_id cannot exceed 200 characters."
        )

    return worker_id


def _marketplace(
    value: str,
) -> str:
    """Validate one durable marketplace identifier."""
    marketplace = value.strip().casefold()

    valid = {
        name
        for name, _ordinal
        in MARKETPLACES
    }

    if marketplace not in valid:
        raise ValueError(
            f"Unsupported marketplace: {value!r}"
        )

    return marketplace


def _marketplace_state(
    value: str,
) -> str:
    """Validate one durable marketplace state."""
    state = value.strip().casefold()

    if state not in MARKETPLACE_STATES:
        raise ValueError(
            f"Unsupported marketplace state: {value!r}"
        )

    return state


def _counter(
    value: int | None,
    *,
    name: str,
) -> int | None:
    """Validate one optional non-negative marketplace counter."""
    if value is None:
        return None

    result = int(value)

    if result < 0:
        raise ValueError(
            f"{name} cannot be negative."
        )

    return result


def _require_schema(
    connection,
) -> None:
    """Raise when the durable account-owned refresh schema is unavailable."""
    row = connection.execute(
        text(
            """
            SELECT
                to_regclass('ops.refresh_job') IS NOT NULL
                    AS refresh_job,
                to_regclass('ops.refresh_marketplace') IS NOT NULL
                    AS refresh_marketplace,
                to_regclass('ops.refresh_event') IS NOT NULL
                    AS refresh_event,
                to_regclass('ops.refresh_job_input') IS NOT NULL
                    AS refresh_job_input,
                EXISTS (
                    SELECT 1 FROM information_schema.columns
                    WHERE table_schema = 'ops'
                      AND table_name = 'refresh_marketplace'
                      AND column_name = 'visible_count'
                ) AS refresh_marketplace_visible_count,
                EXISTS (
                    SELECT 1 FROM information_schema.columns
                    WHERE table_schema = 'ops'
                      AND table_name = 'refresh_marketplace'
                      AND column_name = 'visible_added'
                ) AS refresh_marketplace_visible_added,
                EXISTS (
                    SELECT 1
                    FROM information_schema.columns
                    WHERE table_schema = 'ops'
                      AND table_name = 'refresh_job'
                      AND column_name = 'account_id'
                ) AS refresh_job_account_id,
                EXISTS (
                    SELECT 1
                    FROM information_schema.columns
                    WHERE table_schema = 'ops'
                      AND table_name = 'refresh_job'
                      AND column_name = 'requested_by_user_id'
                ) AS refresh_job_requested_by_user_id
            """
        )
    ).mappings().one()

    required = (
        "refresh_job",
        "refresh_marketplace",
        "refresh_event",
        "refresh_job_input",
        "refresh_marketplace_visible_count",
        "refresh_marketplace_visible_added",
        "refresh_job_account_id",
        "refresh_job_requested_by_user_id",
    )

    if not all(bool(row[key]) for key in required):
        raise RefreshCoordinationUnavailable(
            "Phase-D account-owned durable refresh schema is not installed."
        )



def coordination_schema_ready(
    engine: Engine,
) -> bool:
    """Return whether all durable refresh coordination tables exist."""
    try:
        with engine.connect() as connection:
            _require_schema(
                connection
            )
    except (
        RefreshCoordinationUnavailable,
        SQLAlchemyError,
    ):
        return False

    return True


def _append_event(
    connection,
    *,
    job_id: uuid.UUID,
    event_type: str,
    marketplace: str | None = None,
    message: str | None = None,
    payload: Mapping[str, Any] | None = None,
) -> None:
    """Append one durable operational event."""
    connection.execute(
        text(
            """
            INSERT INTO ops.refresh_event (
                job_id,
                marketplace,
                event_type,
                message,
                payload
            )
            VALUES (
                :job_id,
                :marketplace,
                :event_type,
                :message,
                CAST(
                    :payload AS jsonb
                )
            )
            """
        ),
        {
            "job_id": job_id,
            "marketplace": marketplace,
            "event_type": event_type,
            "message": message,
            "payload": _json_payload(
                payload
            ),
        },
    )


def _json_payload(
    payload: Mapping[str, Any] | None,
) -> str:
    """Return one JSON object suitable for a JSONB bind."""
    import json

    return json.dumps(
        dict(
            payload
            or {}
        ),
        default=str,
        sort_keys=True,
    )


def _marketplace_rows(
    connection,
    job_id: uuid.UUID,
) -> list[dict[str, Any]]:
    """Return marketplace lifecycle rows for one job."""
    rows = connection.execute(
        text(
            """
            SELECT
                job_id,
                marketplace,
                ordinal,
                state,
                started_at,
                finished_at,
                discovered,
                already_known,
                new_count,
                visible_count,
                visible_added,
                detail_scraped,
                detail_skipped,
                discovery_pages,
                consecutive_known_at_stop,
                message,
                error,
                updated_at
            FROM ops.refresh_marketplace
            WHERE job_id = :job_id
            ORDER BY ordinal
            """
        ),
        {
            "job_id": job_id,
        },
    ).mappings()

    return [
        _dictionary(
            row
        )
        for row in rows
    ]


def _event_rows(
    connection,
    job_id: uuid.UUID,
    *,
    limit: int = 100,
) -> list[dict[str, Any]]:
    """Return recent durable events for one refresh job."""
    bounded_limit = max(
        1,
        min(
            int(limit),
            500,
        ),
    )

    rows = connection.execute(
        text(
            """
            SELECT
                id,
                job_id,
                marketplace,
                event_type,
                message,
                payload,
                created_at
            FROM ops.refresh_event
            WHERE job_id = :job_id
            ORDER BY id DESC
            LIMIT :limit
            """
        ),
        {
            "job_id": job_id,
            "limit": bounded_limit,
        },
    ).mappings()

    result = [
        _dictionary(
            row
        )
        for row in rows
    ]

    result.reverse()

    return result


def _job_from_row(
    connection,
    row: Mapping[str, Any],
    *,
    include_events: bool = False,
) -> dict[str, Any]:
    """Build one complete durable refresh-job payload."""
    result = _dictionary(
        row
    )

    job_id = _job_uuid(
        result["id"]
    )

    result[
        "marketplaces"
    ] = _marketplace_rows(
        connection,
        job_id,
    )

    if include_events:
        result[
            "events"
        ] = _event_rows(
            connection,
            job_id,
        )

    return result


def _select_job(
    connection,
    job_id: uuid.UUID,
    *,
    account_id: uuid.UUID | None = None,
    include_events: bool = False,
) -> dict[str, Any] | None:
    """Select one durable refresh job, optionally enforcing ownership."""
    account_predicate = ""
    parameters: dict[str, Any] = {"job_id": job_id}

    if account_id is not None:
        account_predicate = " AND account_id = :account_id"
        parameters["account_id"] = account_id

    row = connection.execute(
        text(
            f"""
            SELECT
                id,
                account_id,
                requested_by_user_id,
                state,
                requested_at,
                requested_by,
                trigger,
                started_at,
                finished_at,
                source_commit,
                lease_owner,
                lease_expires_at,
                heartbeat_at,
                attempt,
                cancel_requested_at,
                message,
                error,
                created_at,
                updated_at
            FROM ops.refresh_job
            WHERE id = :job_id
            {account_predicate}
            """
        ),
        parameters,
    ).mappings().one_or_none()

    if row is None:
        return None

    return _job_from_row(
        connection,
        row,
        include_events=include_events,
    )



def get_refresh_job(
    engine: Engine,
    job_id: str | uuid.UUID,
    *,
    account_id: str | uuid.UUID,
    include_events: bool = False,
) -> dict[str, Any]:
    """Return one durable refresh job only within the owning account."""
    validated_job_id = _job_uuid(job_id)
    validated_account_id = _account_uuid(account_id)

    with engine.connect() as connection:
        _require_schema(connection)

        job = _select_job(
            connection,
            validated_job_id,
            account_id=validated_account_id,
            include_events=include_events,
        )

    if job is None:
        raise RefreshJobNotFound(
            f"Refresh job {validated_job_id} does not exist."
        )

    return job



def get_latest_refresh_job(
    engine: Engine,
    *,
    account_id: str | uuid.UUID,
    include_events: bool = False,
) -> dict[str, Any] | None:
    """Return the newest durable refresh job owned by one account."""
    validated_account_id = _account_uuid(account_id)

    with engine.connect() as connection:
        _require_schema(connection)

        row = connection.execute(
            text(
                """
                SELECT
                    id,
                    account_id,
                    requested_by_user_id,
                    state,
                    requested_at,
                    requested_by,
                    trigger,
                    started_at,
                    finished_at,
                    source_commit,
                    lease_owner,
                    lease_expires_at,
                    heartbeat_at,
                    attempt,
                    cancel_requested_at,
                    message,
                    error,
                    created_at,
                    updated_at
                FROM ops.refresh_job AS job
                WHERE job.account_id = :account_id
                ORDER BY
                    requested_at DESC,
                    created_at DESC,
                    id DESC
                LIMIT 1
                """
            ),
            {"account_id": validated_account_id},
        ).mappings().one_or_none()

        if row is None:
            return None

        return _job_from_row(
            connection,
            row,
            include_events=include_events,
        )



def list_refresh_jobs(
    engine: Engine,
    *,
    account_id: str | uuid.UUID,
    limit: int = 50,
) -> list[dict[str, Any]]:
    """Return newest durable refresh jobs owned by one account."""
    validated_account_id = _account_uuid(account_id)
    bounded_limit = max(1, min(int(limit), 200))

    with engine.connect() as connection:
        _require_schema(connection)

        rows = list(
            connection.execute(
                text(
                    """
                    SELECT
                        id,
                        account_id,
                        requested_by_user_id,
                        state,
                        requested_at,
                        requested_by,
                        trigger,
                        started_at,
                        finished_at,
                        source_commit,
                        lease_owner,
                        lease_expires_at,
                        heartbeat_at,
                        attempt,
                        cancel_requested_at,
                        message,
                        error,
                        created_at,
                        updated_at
                    FROM ops.refresh_job AS job
                    WHERE job.account_id = :account_id
                    ORDER BY
                        requested_at DESC,
                        created_at DESC,
                        id DESC
                    LIMIT :limit
                    """
                ),
                {
                    "account_id": validated_account_id,
                    "limit": bounded_limit,
                },
            ).mappings()
        )

        return [
            _job_from_row(
                connection,
                row,
                include_events=False,
            )
            for row in rows
        ]



def create_refresh_job(
    engine: Engine,
    *,
    account_id: str | uuid.UUID,
    requested_by_user_id: str | uuid.UUID,
    requested_by: str | None = None,
    source_commit: str | None = None,
    trigger: str = "api",
    ebay_input: StructuredEbayJobInput | None = None,
) -> tuple[dict[str, Any], bool]:
    """Create/reuse one queued job within the authenticated account."""
    validated_account_id = _account_uuid(account_id)
    validated_user_id = _account_uuid(
        requested_by_user_id,
        name="requested_by_user_id",
    )
    normalized_trigger = trigger.strip() or "api"
    job_id = uuid.uuid4()

    with account_transaction(
        engine,
        account_id=validated_account_id,
        user_id=validated_user_id,
    ) as connection:
        _require_schema(connection)

        membership = connection.execute(
            text(
                """
                SELECT 1
                FROM identity.account_member
                WHERE account_id = :account_id
                  AND user_id = :user_id
                """
            ),
            {
                "account_id": validated_account_id,
                "user_id": validated_user_id,
            },
        ).scalar_one_or_none()

        if membership is None:
            raise RefreshCoordinationError(
                "Requested user is not a member of the refresh account."
            )

        connection.execute(
            text(
                """
                SELECT pg_advisory_xact_lock(:lock_key)
                """
            ),
            {"lock_key": _COORDINATION_LOCK_KEY},
        )

        active = connection.execute(
            text(
                """
                SELECT
                    id,
                    account_id,
                    requested_by_user_id,
                    state,
                    requested_at,
                    requested_by,
                    trigger,
                    started_at,
                    finished_at,
                    source_commit,
                    lease_owner,
                    lease_expires_at,
                    heartbeat_at,
                    attempt,
                    cancel_requested_at,
                    message,
                    error,
                    created_at,
                    updated_at
                FROM ops.refresh_job AS job
                WHERE job.account_id = :account_id
                  AND state IN ('queued', 'running')
                ORDER BY requested_at
                LIMIT 1
                FOR UPDATE
                """
            ),
            {"account_id": validated_account_id},
        ).mappings().one_or_none()

        if active is not None:
            existing_input = get_refresh_job_input_from_connection(
                connection,
                active["id"],
            )
            if ebay_input is not None and (
                existing_input is None
                or existing_input.sha256 != ebay_input.sha256
            ):
                raise ValueError(
                    "An active refresh already exists with a different "
                    "structured eBay input."
                )
            return (
                _job_from_row(connection, active),
                False,
            )

        row = connection.execute(
            text(
                """
                INSERT INTO ops.refresh_job (
                    id,
                    account_id,
                    requested_by_user_id,
                    state,
                    requested_by,
                    trigger,
                    source_commit,
                    message
                )
                VALUES (
                    :job_id,
                    :account_id,
                    :requested_by_user_id,
                    'queued',
                    :requested_by,
                    :trigger,
                    :source_commit,
                    'Waiting for the persistent marketplace worker.'
                )
                RETURNING
                    id,
                    account_id,
                    requested_by_user_id,
                    state,
                    requested_at,
                    requested_by,
                    trigger,
                    started_at,
                    finished_at,
                    source_commit,
                    lease_owner,
                    lease_expires_at,
                    heartbeat_at,
                    attempt,
                    cancel_requested_at,
                    message,
                    error,
                    created_at,
                    updated_at
                """
            ),
            {
                "job_id": job_id,
                "account_id": validated_account_id,
                "requested_by_user_id": validated_user_id,
                "requested_by": requested_by,
                "trigger": normalized_trigger,
                "source_commit": source_commit,
            },
        ).mappings().one()

        if ebay_input is not None:
            persist_refresh_job_input(
                connection,
                job_id=job_id,
                ebay_input=ebay_input,
            )

        connection.execute(
            text(
                """
                INSERT INTO ops.refresh_marketplace (
                    job_id,
                    marketplace,
                    ordinal,
                    state,
                    message
                )
                VALUES (
                    :job_id,
                    :marketplace,
                    :ordinal,
                    'waiting',
                    'Waiting for marketplace execution.'
                )
                """
            ),
            [
                {
                    "job_id": job_id,
                    "marketplace": marketplace,
                    "ordinal": ordinal,
                }
                for marketplace, ordinal in MARKETPLACES
            ],
        )

        _append_event(
            connection,
            job_id=job_id,
            event_type="job_queued",
            message="Durable marketplace refresh job queued.",
            payload={
                "account_id": str(validated_account_id),
                "requested_by_user_id": str(validated_user_id),
                "trigger": normalized_trigger,
                "requested_by": requested_by,
                "source_commit": source_commit,
            },
        )

        return (
            _job_from_row(connection, row),
            True,
        )



def requeue_expired_refresh_jobs(
    engine: Engine,
    *,
    limit: int = 10,
) -> list[uuid.UUID]:
    """Requeue running jobs whose worker lease has expired."""
    bounded_limit = max(
        1,
        min(
            int(limit),
            100,
        ),
    )

    recovered: list[
        uuid.UUID
    ] = []

    with engine.begin() as connection:
        _require_schema(
            connection
        )

        rows = list(
            connection.execute(
                text(
                    """
                    SELECT
                        id,
                        lease_owner
                    FROM ops.refresh_job
                    WHERE state = 'running'
                      AND lease_expires_at
                            < now()
                    ORDER BY lease_expires_at
                    FOR UPDATE SKIP LOCKED
                    LIMIT :limit
                    """
                ),
                {
                    "limit": bounded_limit,
                },
            ).mappings()
        )

        for row in rows:
            job_id = _job_uuid(
                row["id"]
            )

            previous_owner = row[
                "lease_owner"
            ]

            connection.execute(
                text(
                    """
                    UPDATE ops.refresh_job
                    SET
                        state = 'queued',
                        lease_owner = NULL,
                        lease_expires_at = NULL,
                        heartbeat_at = NULL,
                        finished_at = NULL,
                        message = (
                            'Worker lease expired; queued for retry.'
                        ),
                        error = NULL,
                        updated_at = now()
                    WHERE id = :job_id
                    """
                ),
                {
                    "job_id": job_id,
                },
            )

            connection.execute(
                text(
                    """
                    UPDATE ops.refresh_marketplace
                    SET
                        state = 'waiting',
                        started_at = NULL,
                        finished_at = NULL,
                        discovered = 0,
                        already_known = 0,
                        new_count = 0,
                        detail_scraped = 0,
                        detail_skipped = 0,
                        discovery_pages = 0,
                        consecutive_known_at_stop = 0,
                        message = (
                            'Waiting for marketplace execution.'
                        ),
                        error = NULL,
                        updated_at = now()
                    WHERE job_id = :job_id
                    """
                ),
                {
                    "job_id": job_id,
                },
            )

            _append_event(
                connection,
                job_id=job_id,
                event_type=(
                    "job_lease_expired"
                ),
                message=(
                    "Expired worker lease recovered; job requeued."
                ),
                payload={
                    "previous_owner":
                        previous_owner,
                },
            )

            recovered.append(
                job_id
            )

    return recovered


def claim_next_refresh_job(
    engine: Engine,
    *,
    worker_id: str,
    lease_seconds: int = 1800,
) -> dict[str, Any] | None:
    """Claim the oldest queued job with a durable worker lease."""
    validated_worker_id = _worker_id(
        worker_id
    )

    validated_lease = int(
        lease_seconds
    )

    if validated_lease < 30:
        raise ValueError(
            "lease_seconds must be at least 30."
        )

    with engine.begin() as connection:
        _require_schema(
            connection
        )

        connection.execute(
            text(
                """
                SELECT pg_advisory_xact_lock(
                    :lock_key
                )
                """
            ),
            {
                "lock_key":
                    _COORDINATION_LOCK_KEY,
            },
        )

        running = connection.execute(
            text(
                """
                SELECT id
                FROM ops.refresh_job
                WHERE state = 'running'
                  AND lease_expires_at
                        >= now()
                LIMIT 1
                FOR UPDATE
                """
            )
        ).scalar_one_or_none()

        if running is not None:
            return None

        row = connection.execute(
            text(
                """
                SELECT id
                FROM ops.refresh_job
                WHERE state = 'queued'
                ORDER BY
                    requested_at,
                    created_at,
                    id
                FOR UPDATE SKIP LOCKED
                LIMIT 1
                """
            )
        ).mappings().one_or_none()

        if row is None:
            return None

        job_id = _job_uuid(
            row["id"]
        )

        claimed = connection.execute(
            text(
                """
                UPDATE ops.refresh_job
                SET
                    state = 'running',
                    lease_owner = :worker_id,
                    lease_expires_at = (
                        now()
                        + make_interval(
                            secs => :lease_seconds
                        )
                    ),
                    heartbeat_at = now(),
                    started_at = COALESCE(
                        started_at,
                        now()
                    ),
                    finished_at = NULL,
                    attempt = attempt + 1,
                    message = (
                        'Persistent marketplace worker claimed the job.'
                    ),
                    error = NULL,
                    updated_at = now()
                WHERE id = :job_id
                  AND state = 'queued'
                RETURNING
                    id,
                    account_id,
                    requested_by_user_id,
                    state,
                    requested_at,
                    requested_by,
                    trigger,
                    started_at,
                    finished_at,
                    source_commit,
                    lease_owner,
                    lease_expires_at,
                    heartbeat_at,
                    attempt,
                    cancel_requested_at,
                    message,
                    error,
                    created_at,
                    updated_at
                """
            ),
            {
                "worker_id":
                    validated_worker_id,
                "lease_seconds":
                    validated_lease,
                "job_id":
                    job_id,
            },
        ).mappings().one_or_none()

        if claimed is None:
            return None

        _append_event(
            connection,
            job_id=job_id,
            event_type="job_claimed",
            message=(
                "Persistent marketplace worker claimed the job."
            ),
            payload={
                "worker_id":
                    validated_worker_id,
                "lease_seconds":
                    validated_lease,
            },
        )

        return _job_from_row(
            connection,
            claimed,
        )


def heartbeat_refresh_job(
    engine: Engine,
    *,
    job_id: str | uuid.UUID,
    worker_id: str,
    lease_seconds: int = 1800,
) -> datetime:
    """Extend one running job lease owned by the worker."""
    validated_job_id = _job_uuid(
        job_id
    )

    validated_worker_id = _worker_id(
        worker_id
    )

    validated_lease = int(
        lease_seconds
    )

    if validated_lease < 30:
        raise ValueError(
            "lease_seconds must be at least 30."
        )

    with engine.begin() as connection:
        _require_schema(
            connection
        )

        heartbeat = connection.execute(
            text(
                """
                UPDATE ops.refresh_job
                SET
                    heartbeat_at = now(),
                    lease_expires_at = (
                        now()
                        + make_interval(
                            secs => :lease_seconds
                        )
                    ),
                    updated_at = now()
                WHERE id = :job_id
                  AND state = 'running'
                  AND lease_owner = :worker_id
                  AND lease_expires_at
                        >= now()
                RETURNING heartbeat_at
                """
            ),
            {
                "job_id":
                    validated_job_id,
                "worker_id":
                    validated_worker_id,
                "lease_seconds":
                    validated_lease,
            },
        ).scalar_one_or_none()

    if heartbeat is None:
        raise RefreshLeaseLost(
            "The refresh worker no longer owns "
            f"job {validated_job_id}."
        )

    return heartbeat


def update_marketplace_state(
    engine: Engine,
    *,
    job_id: str | uuid.UUID,
    worker_id: str,
    marketplace: str,
    state: str,
    discovered: int | None = None,
    already_known: int | None = None,
    new_count: int | None = None,
    visible_count: int | None = None,
    visible_added: int | None = None,
    detail_scraped: int | None = None,
    detail_skipped: int | None = None,
    discovery_pages: int | None = None,
    consecutive_known_at_stop: int | None = None,
    message: str | None = None,
    error: str | None = None,
) -> dict[str, Any]:
    """Persist one marketplace transition and its latest counters."""
    validated_job_id = _job_uuid(
        job_id
    )

    validated_worker_id = _worker_id(
        worker_id
    )

    validated_marketplace = _marketplace(
        marketplace
    )

    validated_state = _marketplace_state(
        state
    )

    counters = {
        "discovered":
            _counter(
                discovered,
                name="discovered",
            ),
        "already_known":
            _counter(
                already_known,
                name="already_known",
            ),
        "new_count":
            _counter(
                new_count,
                name="new_count",
            ),
        "visible_count": _counter(visible_count, name="visible_count"),
        "visible_added": _counter(visible_added, name="visible_added"),
        "detail_scraped":
            _counter(
                detail_scraped,
                name="detail_scraped",
            ),
        "detail_skipped":
            _counter(
                detail_skipped,
                name="detail_skipped",
            ),
        "discovery_pages":
            _counter(
                discovery_pages,
                name="discovery_pages",
            ),
        "consecutive_known_at_stop":
            _counter(
                consecutive_known_at_stop,
                name=(
                    "consecutive_known_at_stop"
                ),
            ),
    }

    with engine.begin() as connection:
        _require_schema(
            connection
        )

        owned = connection.execute(
            text(
                """
                SELECT 1
                FROM ops.refresh_job
                WHERE id = :job_id
                  AND state = 'running'
                  AND lease_owner = :worker_id
                  AND lease_expires_at
                        >= now()
                FOR UPDATE
                """
            ),
            {
                "job_id":
                    validated_job_id,
                "worker_id":
                    validated_worker_id,
            },
        ).scalar_one_or_none()

        if owned is None:
            raise RefreshLeaseLost(
                "The refresh worker no longer owns "
                f"job {validated_job_id}."
            )

        row = connection.execute(
            text(
                """
                UPDATE ops.refresh_marketplace
                SET
                    state = :state,
                    started_at = CASE
                        WHEN :state = 'running'
                        THEN COALESCE(
                            started_at,
                            now()
                        )
                        ELSE started_at
                    END,
                    finished_at = CASE
                        WHEN :state IN (
                            'done',
                            'failed',
                            'skipped',
                            'authentication_required',
                            'awaiting_handoff'
                        )
                        THEN now()
                        WHEN :state = 'running'
                        THEN NULL
                        ELSE finished_at
                    END,
                    discovered = COALESCE(
                        :discovered,
                        discovered
                    ),
                    already_known = COALESCE(
                        :already_known,
                        already_known
                    ),
                    new_count = COALESCE(
                        :new_count,
                        new_count
                    ),
                    visible_count = COALESCE(:visible_count, visible_count),
                    visible_added = COALESCE(:visible_added, visible_added),
                    detail_scraped = COALESCE(
                        :detail_scraped,
                        detail_scraped
                    ),
                    detail_skipped = COALESCE(
                        :detail_skipped,
                        detail_skipped
                    ),
                    discovery_pages = COALESCE(
                        :discovery_pages,
                        discovery_pages
                    ),
                    consecutive_known_at_stop =
                        COALESCE(
                            :consecutive_known_at_stop,
                            consecutive_known_at_stop
                        ),
                    message = COALESCE(
                        :message,
                        message
                    ),
                    error = COALESCE(
                        :error,
                        error
                    ),
                    updated_at = now()
                WHERE job_id = :job_id
                  AND marketplace = :marketplace
                RETURNING
                    job_id,
                    marketplace,
                    ordinal,
                    state,
                    started_at,
                    finished_at,
                    discovered,
                    already_known,
                    new_count,
                    visible_count,
                    visible_added,
                    detail_scraped,
                    detail_skipped,
                    discovery_pages,
                    consecutive_known_at_stop,
                    message,
                    error,
                    updated_at
                """
            ),
            {
                "job_id":
                    validated_job_id,
                "marketplace":
                    validated_marketplace,
                "state":
                    validated_state,
                "message":
                    message,
                "error":
                    error,
                **counters,
            },
        ).mappings().one_or_none()

        if row is None:
            raise RefreshCoordinationError(
                "Marketplace lifecycle row is missing for "
                f"{validated_marketplace}."
            )

        _append_event(
            connection,
            job_id=validated_job_id,
            marketplace=(
                validated_marketplace
            ),
            event_type=(
                "marketplace_"
                + validated_state
            ),
            message=message,
            payload={
                key: value
                for key, value
                in counters.items()
                if value is not None
            },
        )

        return _dictionary(
            row
        )


def mark_refresh_job_completed(
    engine: Engine,
    *,
    job_id: str | uuid.UUID,
    worker_id: str,
    message: str = "Marketplace refresh completed.",
) -> dict[str, Any]:
    """Complete a job after every marketplace is terminal-successful."""
    validated_job_id = _job_uuid(
        job_id
    )

    validated_worker_id = _worker_id(
        worker_id
    )

    with engine.begin() as connection:
        _require_schema(
            connection
        )

        marketplace_rows = list(
            connection.execute(
                text(
                    """
                    SELECT
                        marketplace,
                        state
                    FROM ops.refresh_marketplace
                    WHERE job_id = :job_id
                    ORDER BY ordinal
                    FOR UPDATE
                    """
                ),
                {
                    "job_id":
                        validated_job_id,
                },
            ).mappings()
        )

        states = [
            str(row["state"])
            for row in marketplace_rows
        ]

        if len(states) != len(
            MARKETPLACES
        ):
            raise RefreshCoordinationError(
                "Refresh job does not contain every marketplace row."
            )

        if any(
            state not in COMPLETABLE_MARKETPLACE_STATES
            for state in states
        ):
            raise RefreshCoordinationError(
                "Cannot complete a refresh job while "
                "marketplaces are non-terminal or failed."
            )

        sign_in = [
            str(row["marketplace"])
            for row in marketplace_rows
            if str(row["state"]) == "authentication_required"
        ]
        handoff = [
            str(row["marketplace"])
            for row in marketplace_rows
            if str(row["state"]) == "awaiting_handoff"
        ]
        if (
            message == "Marketplace refresh completed."
            and (sign_in or handoff)
        ):
            notes = []
            if sign_in:
                notes.append(
                    ", ".join(sign_in)
                    + " requires sign-in"
                )
            if handoff:
                notes.append(
                    ", ".join(handoff)
                    + " is awaiting an external handoff"
                )
            message = (
                "Refresh finished. "
                + ". ".join(notes)
                + "."
            )

        row = connection.execute(
            text(
                """
                UPDATE ops.refresh_job
                SET
                    state = 'completed',
                    finished_at = now(),
                    lease_owner = NULL,
                    lease_expires_at = NULL,
                    heartbeat_at = NULL,
                    message = :message,
                    error = NULL,
                    updated_at = now()
                WHERE id = :job_id
                  AND state = 'running'
                  AND lease_owner = :worker_id
                  AND lease_expires_at
                        >= now()
                RETURNING
                    id,
                    account_id,
                    requested_by_user_id,
                    state,
                    requested_at,
                    requested_by,
                    trigger,
                    started_at,
                    finished_at,
                    source_commit,
                    lease_owner,
                    lease_expires_at,
                    heartbeat_at,
                    attempt,
                    cancel_requested_at,
                    message,
                    error,
                    created_at,
                    updated_at
                """
            ),
            {
                "job_id":
                    validated_job_id,
                "worker_id":
                    validated_worker_id,
                "message":
                    message,
            },
        ).mappings().one_or_none()

        if row is None:
            raise RefreshLeaseLost(
                "The refresh worker no longer owns "
                f"job {validated_job_id}."
            )

        _append_event(
            connection,
            job_id=validated_job_id,
            event_type="job_completed",
            message=message,
        )

        completed = _job_from_row(
            connection,
            row,
        )

    run_warehouse_backup_best_effort(
        repo_root=_REPO_ROOT,
        reason=f"refresh_job_completed:{validated_job_id}",
    )
    return completed


def mark_refresh_job_failed(
    engine: Engine,
    *,
    job_id: str | uuid.UUID,
    worker_id: str,
    error: str,
    marketplace: str | None = None,
    message: str = "Marketplace refresh failed.",
) -> dict[str, Any]:
    """Fail one running job owned by the worker."""
    validated_job_id = _job_uuid(
        job_id
    )

    validated_worker_id = _worker_id(
        worker_id
    )

    validated_marketplace = (
        _marketplace(
            marketplace
        )
        if marketplace
        else None
    )

    normalized_error = (
        error.strip()
        or "Unknown marketplace refresh failure."
    )

    with engine.begin() as connection:
        _require_schema(
            connection
        )

        if validated_marketplace:
            connection.execute(
                text(
                    """
                    UPDATE ops.refresh_marketplace
                    SET
                        state = 'failed',
                        finished_at = now(),
                        message = :message,
                        error = :error,
                        updated_at = now()
                    WHERE job_id = :job_id
                      AND marketplace = :marketplace
                    """
                ),
                {
                    "job_id":
                        validated_job_id,
                    "marketplace":
                        validated_marketplace,
                    "message":
                        message,
                    "error":
                        normalized_error,
                },
            )

        row = connection.execute(
            text(
                """
                UPDATE ops.refresh_job
                SET
                    state = 'failed',
                    finished_at = now(),
                    lease_owner = NULL,
                    lease_expires_at = NULL,
                    heartbeat_at = NULL,
                    message = :message,
                    error = :error,
                    updated_at = now()
                WHERE id = :job_id
                  AND state = 'running'
                  AND lease_owner = :worker_id
                  AND lease_expires_at
                        >= now()
                RETURNING
                    id,
                    account_id,
                    requested_by_user_id,
                    state,
                    requested_at,
                    requested_by,
                    trigger,
                    started_at,
                    finished_at,
                    source_commit,
                    lease_owner,
                    lease_expires_at,
                    heartbeat_at,
                    attempt,
                    cancel_requested_at,
                    message,
                    error,
                    created_at,
                    updated_at
                """
            ),
            {
                "job_id":
                    validated_job_id,
                "worker_id":
                    validated_worker_id,
                "message":
                    message,
                "error":
                    normalized_error,
            },
        ).mappings().one_or_none()

        if row is None:
            raise RefreshLeaseLost(
                "The refresh worker no longer owns "
                f"job {validated_job_id}."
            )

        _append_event(
            connection,
            job_id=validated_job_id,
            marketplace=(
                validated_marketplace
            ),
            event_type="job_failed",
            message=message,
            payload={
                "error":
                    normalized_error,
            },
        )

        return _job_from_row(
            connection,
            row,
        )


def release_refresh_job(
    engine: Engine,
    *,
    job_id: str | uuid.UUID,
    worker_id: str,
    reason: str = "Worker shutdown requested.",
) -> bool:
    """Release a running lease and requeue the job for another worker."""
    validated_job_id = _job_uuid(
        job_id
    )

    validated_worker_id = _worker_id(
        worker_id
    )

    with engine.begin() as connection:
        _require_schema(
            connection
        )

        released = connection.execute(
            text(
                """
                UPDATE ops.refresh_job
                SET
                    state = 'queued',
                    lease_owner = NULL,
                    lease_expires_at = NULL,
                    heartbeat_at = NULL,
                    finished_at = NULL,
                    message = :reason,
                    error = NULL,
                    updated_at = now()
                WHERE id = :job_id
                  AND state = 'running'
                  AND lease_owner = :worker_id
                RETURNING id
                """
            ),
            {
                "job_id":
                    validated_job_id,
                "worker_id":
                    validated_worker_id,
                "reason":
                    reason,
            },
        ).scalar_one_or_none()

        if released is None:
            return False

        connection.execute(
            text(
                """
                UPDATE ops.refresh_marketplace
                SET
                    state = 'waiting',
                    started_at = NULL,
                    finished_at = NULL,
                    discovered = 0,
                    already_known = 0,
                    new_count = 0,
                    detail_scraped = 0,
                    detail_skipped = 0,
                    discovery_pages = 0,
                    consecutive_known_at_stop = 0,
                    message = (
                        'Waiting for marketplace execution.'
                    ),
                    error = NULL,
                    updated_at = now()
                WHERE job_id = :job_id
                """
            ),
            {
                "job_id":
                    validated_job_id,
            },
        )

        _append_event(
            connection,
            job_id=validated_job_id,
            event_type="job_requeued",
            message=reason,
            payload={
                "previous_owner":
                    validated_worker_id,
            },
        )

    return True


def request_refresh_job_cancel(
    engine: Engine,
    *,
    job_id: str | uuid.UUID,
) -> dict[str, Any]:
    """Record a cancellation request without killing a worker process."""
    validated_job_id = _job_uuid(
        job_id
    )

    with engine.begin() as connection:
        _require_schema(
            connection
        )

        row = connection.execute(
            text(
                """
                UPDATE ops.refresh_job
                SET
                    cancel_requested_at = COALESCE(
                        cancel_requested_at,
                        now()
                    ),
                    message = (
                        'Cancellation requested.'
                    ),
                    updated_at = now()
                WHERE id = :job_id
                  AND state IN (
                    'queued',
                    'running'
                  )
                RETURNING
                    id,
                    account_id,
                    requested_by_user_id,
                    state,
                    requested_at,
                    requested_by,
                    trigger,
                    started_at,
                    finished_at,
                    source_commit,
                    lease_owner,
                    lease_expires_at,
                    heartbeat_at,
                    attempt,
                    cancel_requested_at,
                    message,
                    error,
                    created_at,
                    updated_at
                """
            ),
            {
                "job_id":
                    validated_job_id,
            },
        ).mappings().one_or_none()

        if row is None:
            existing = _select_job(
                connection,
                validated_job_id,
            )

            if existing is None:
                raise RefreshJobNotFound(
                    f"Refresh job {validated_job_id} does not exist."
                )

            return existing

        _append_event(
            connection,
            job_id=validated_job_id,
            event_type=(
                "job_cancel_requested"
            ),
            message=(
                "Cancellation requested."
            ),
        )

        return _job_from_row(
            connection,
            row,
        )


def cancel_queued_refresh_job(
    engine: Engine,
    *,
    job_id: str | uuid.UUID,
) -> bool:
    """Cancel a job that has not been claimed yet."""
    validated_job_id = _job_uuid(
        job_id
    )

    with engine.begin() as connection:
        _require_schema(
            connection
        )

        cancelled = connection.execute(
            text(
                """
                UPDATE ops.refresh_job
                SET
                    state = 'cancelled',
                    finished_at = now(),
                    message = (
                        'Queued refresh cancelled.'
                    ),
                    updated_at = now()
                WHERE id = :job_id
                  AND state = 'queued'
                RETURNING id
                """
            ),
            {
                "job_id":
                    validated_job_id,
            },
        ).scalar_one_or_none()

        if cancelled is None:
            return False

        connection.execute(
            text(
                """
                UPDATE ops.refresh_marketplace
                SET
                    state = 'skipped',
                    finished_at = now(),
                    message = (
                        'Refresh job cancelled before execution.'
                    ),
                    updated_at = now()
                WHERE job_id = :job_id
                """
            ),
            {
                "job_id":
                    validated_job_id,
            },
        )

        _append_event(
            connection,
            job_id=validated_job_id,
            event_type="job_cancelled",
            message=(
                "Queued refresh cancelled."
            ),
        )

    return True


def refresh_job_to_ui_status(
    job: Mapping[str, Any],
) -> dict[str, Any]:
    """Translate durable rows into the existing Streamlit progress contract."""
    state = str(
        job.get(
            "state",
            "idle",
        )
    ).casefold()

    marketplace_rows = job.get(
        "marketplaces",
        []
    )

    marketplace_states = {
        marketplace:
            "waiting"
        for marketplace, _ordinal
        in MARKETPLACES
    }

    summary_marketplaces: dict[
        str,
        dict[str, Any],
    ] = {}

    if isinstance(
        marketplace_rows,
        list,
    ):
        for raw_row in marketplace_rows:
            if not isinstance(
                raw_row,
                Mapping,
            ):
                continue

            marketplace = str(
                raw_row.get(
                    "marketplace",
                    "",
                )
            ).casefold()

            if marketplace not in marketplace_states:
                continue

            marketplace_state = str(
                raw_row.get(
                    "state",
                    "waiting",
                )
            ).casefold()

            raw_message = str(
                raw_row.get(
                    "message"
                )
                or ""
            )

            raw_error = str(
                raw_row.get(
                    "error"
                )
                or ""
            )

            marketplace_context = (
                raw_message
                + "\n"
                + raw_error
            ).casefold()

            if (
                marketplace_state == "running"
                and state not in {
                    "queued",
                    "running",
                }
            ):
                if (
                    "exited with status" in marketplace_context
                    or "marketplace failed" in marketplace_context
                    or "execution failed" in marketplace_context
                ):
                    marketplace_state = "failed"
                else:
                    marketplace_state = "interrupted"
            elif marketplace_state == "skipped":
                if (
                    "refresh was interrupted"
                    in marketplace_context
                    or (
                        "interrupted because "
                        "the runner stopped"
                        in marketplace_context
                    )
                ):
                    marketplace_state = (
                        "interrupted"
                    )
                elif (
                    "not reached because the "
                    "refresh runner stopped"
                    in marketplace_context
                    or (
                        "cancelled before execution"
                        in marketplace_context
                    )
                ):
                    marketplace_state = (
                        "not_run"
                    )
                else:
                    marketplace_state = (
                        "unavailable"
                    )

            marketplace_states[
                marketplace
            ] = marketplace_state

            summary_marketplaces[
                marketplace
            ] = {
                "visible_count":
                    int(
                        raw_row.get(
                            "visible_count",
                            0,
                        )
                        or 0
                    ),
                "visible_added":
                    int(
                        raw_row.get(
                            "visible_added",
                            0,
                        )
                        or 0
                    ),
                "newly_ingested":
                    int(
                        raw_row.get(
                            "new_count",
                            0,
                        )
                        or 0
                    ),
                "discovered":
                    int(
                        raw_row.get(
                            "discovered",
                            0,
                        )
                        or 0
                    ),
                "already_known":
                    int(
                        raw_row.get(
                            "already_known",
                            0,
                        )
                        or 0
                    ),
                "detail_scraped":
                    int(
                        raw_row.get(
                            "detail_scraped",
                            0,
                        )
                        or 0
                    ),
                "detail_skipped":
                    int(
                        raw_row.get(
                            "detail_skipped",
                            0,
                        )
                        or 0
                    ),
                "discovery_pages":
                    int(
                        raw_row.get(
                            "discovery_pages",
                            0,
                        )
                        or 0
                    ),
                "consecutive_known_at_stop":
                    int(
                        raw_row.get(
                            "consecutive_known_at_stop",
                            0,
                        )
                        or 0
                    ),
                "message": str(raw_row.get("message") or ""),
                "error": str(raw_row.get("error") or ""),
            }

    phase = state.replace(
        "_",
        " ",
    ).title()

    if state == "running":
        phase = "Refreshing"

        for marketplace, _ordinal in MARKETPLACES:
            if marketplace_states[
                marketplace
            ] == "running":
                phase = marketplace
                break

    terminal_states = {
        "done",
        "failed",
        "unavailable",
        "awaiting_handoff",
        "authentication_required",
        "not_run",
        "interrupted",
    }

    terminal_count = sum(
        marketplace_state
        in terminal_states
        for marketplace_state
        in marketplace_states.values()
    )

    successful_count = sum(
        marketplace_state == "done"
        for marketplace_state
        in marketplace_states.values()
    )

    progress = int(
        (
            successful_count
            / len(MARKETPLACES)
        )
        * 100
    )

    execution_progress = int(
        (
            terminal_count
            / len(MARKETPLACES)
        )
        * 100
    )

    if (
        state == "running"
        and terminal_count
        == len(MARKETPLACES)
    ):
        phase = "Finalizing"

    if state == "completed":
        unavailable_count = sum(
            marketplace_state == "unavailable"
            for marketplace_state
            in marketplace_states.values()
        )

        failed_count = sum(
            marketplace_state == "failed"
            for marketplace_state
            in marketplace_states.values()
        )

        rate_limited_count = sum(
            marketplace_state == "rate_limited"
            for marketplace_state
            in marketplace_states.values()
        )

        if unavailable_count or failed_count:
            phase = "Finished with unavailable marketplaces"
        elif rate_limited_count:
            phase = "Completed with rate limits"
        else:
            phase = "Completed"

    return {
        "schema":
            "auction-refresh-job/postgres-v1",
        "job_id":
            str(
                job.get(
                    "id",
                    "",
                )
            ),
        "state":
            state,
        "status":
            state,
        "phase":
            phase,
        "message":
            str(
                job.get(
                    "message",
                    "",
                )
                or ""
            ),
        "error":
            job.get(
                "error"
            ),
        "trigger":
            job.get(
                "trigger"
            ),
        "requested_at":
            job.get(
                "requested_at"
            ),
        "started_at":
            job.get(
                "started_at"
            ),
        "finished_at":
            job.get(
                "finished_at"
            ),
        "updated_at":
            job.get(
                "updated_at"
            ),
        "attempt":
            int(
                job.get(
                    "attempt",
                    0,
                )
                or 0
            ),
        "progress":
            progress,
        "execution_progress":
            execution_progress,
        "marketplace_states":
            marketplace_states,
        "source_states":
            dict(
                marketplace_states
            ),
        "total_visible":
            sum(
                int(
                    details.get(
                        "visible_count",
                        0,
                    )
                    or 0
                )
                for details
                in summary_marketplaces.values()
            ),
        "summary": {
            "marketplaces":
                summary_marketplaces,
        },
    }
