"""Retrieve and safely ingest current Buyee, eBay, and Gripsweat data."""

from __future__ import annotations

import argparse
import csv
import fcntl
import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import time
from collections.abc import Mapping
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import psycopg
from psycopg.rows import dict_row

from auction_etl.browser import buyee_owner, ebay_owner
from auction_etl.browser.ebay_owner import owner_socket_path
from auction_etl.database.session import engine as warehouse_engine
from auction_etl.runtime_authority import cloud_runtime_detected
from auction_etl.services.discogs_fill import fill_unmatched_identities


DEFAULT_PSQL_URL = (
    "postgresql://auction:auction@127.0.0.1:5544/"
    "auction_warehouse"
)
DEFAULT_SQLALCHEMY_URL = (
    "postgresql+psycopg://auction:auction@127.0.0.1:5544/"
    "auction_warehouse"
)
DEFAULT_EXPECTED_DATABASE_NAME = "auction_warehouse"
DEFAULT_EXPECTED_DATABASE_USER = "auction"

BUYEE_URL = (
    "https://buyee.jp/myorders/watchlist/closed"
)


BUYEE_AUTHENTICATION_REQUIRED_EXIT_CODE = 2
BUYEE_VERIFICATION_TIMEOUT_EXIT_CODE = 3
BUYEE_ACCESS_BLOCKED_EXIT_CODE = 4

BUYEE_MAINTENANCE_EXIT_CODE = 5
BUYEE_SOURCE_AVAILABLE = (
    "BUYEE_SOURCE_AVAILABLE"
)
BUYEE_SOURCE_UNAVAILABLE_ACCESS_BLOCKED = (
    "BUYEE_SOURCE_UNAVAILABLE_ACCESS_BLOCKED"
)

BUYEE_SOURCE_UNAVAILABLE_MAINTENANCE = (
    "BUYEE_SOURCE_UNAVAILABLE_MAINTENANCE"
)

# BUYEE_SOURCE_UNAVAILABLE_ACCESS_BLOCKED_CONTRACT_V2


class CommandFailure(RuntimeError):
    """Raised when a child command fails."""


def close_marketplace_browsers() -> None:
    """Shut down headed eBay/Buyee owners after a successful refresh.

    Successful runs should not leave blank Chrome windows on the desktop.
    Owners are started again on the next refresh via ensure_*_owner. If a
    challenge was mid-clear (authentication_required), the caller skips this
    so the signed-in window stays open for the collector.
    """
    log = logging.getLogger("latest-auction-refresh")

    def _shutdown_one(*, label: str, health_fn, request_fn) -> None:
        try:
            metadata = health_fn(timeout_seconds=2.0)
        except Exception as exc:  # noqa: BLE001 — owner may already be gone
            log.info("%s owner not running (%s); nothing to close.", label, exc)
            return
        owner_pid = int(metadata.get("pid") or 0)
        try:
            request_fn("shutdown", timeout_seconds=5.0)
        except Exception as exc:  # noqa: BLE001
            log.warning("%s owner shutdown request failed: %s", label, exc)
            return
        if owner_pid <= 0:
            log.info("%s owner shutdown requested (no pid).", label)
            return
        deadline = time.monotonic() + 30.0
        while time.monotonic() < deadline:
            try:
                os.kill(owner_pid, 0)
            except ProcessLookupError:
                log.info("%s owner closed (pid %s).", label, owner_pid)
                return
            time.sleep(0.1)
        log.warning(
            "%s owner pid %s did not exit after shutdown; leaving it alone.",
            label,
            owner_pid,
        )

    _shutdown_one(
        label="eBay",
        health_fn=ebay_owner.health,
        request_fn=ebay_owner.request,
    )
    _shutdown_one(
        label="Buyee",
        health_fn=buyee_owner.health,
        request_fn=buyee_owner.request,
    )


BUYEE_PUBLIC_AUTHENTICATION_REDIRECT_MARKER = (
    "BUYEE_PUBLIC_RESULT=AUTHENTICATION_REDIRECT"
)


def parse_arguments() -> argparse.Namespace:
    """Parse command-line arguments."""
    parser = argparse.ArgumentParser(
        description=(
            "Run a protected all-source Auction ETL refresh."
        ),
    )
    parser.add_argument(
        "--database-url",
        default=os.environ.get(
            "DATABASE_URL",
            DEFAULT_SQLALCHEMY_URL,
        ),
    )
    parser.add_argument(
        "--buyee-profile",
        default=os.environ.get(
            "AUCTION_BUYEE_PROFILE",
            "buyee",
        ),
    )
    parser.add_argument(
        "--require-all-sources",
        action="store_true",
        help=(
            "Fail if Buyee or eBay is unavailable instead of "
            "continuing in degraded mode."
        ),
    )
    parser.add_argument(
        "--skip-buyee",
        action="store_true",
        help=(
            "Skip the Buyee watchlist step (Yahoo JP is the Japan comps path)."
        ),
    )
    parser.add_argument(
        "--skip-buyee-detail",
        action="store_true",
        help=(
            "Skip Buyee HTTPS detail and WAF headed fallback "
            "(largest refresh latency source)."
        ),
    )
    parser.add_argument(
        "--yahoo-pages",
        type=int,
        default=2,
        help="Max newest-first Yahoo search pages per artist per marketplace.",
    )
    parser.add_argument(
        "--lookback-days",
        type=int,
        default=3,
        help=(
            "Daily scrape floor: stop once pages are at/before "
            "max(ending)-N days from PostgreSQL (default 3). "
            "Applies to Gripsweat pagination; Yahoo already uses novelty."
        ),
    )
    parser.add_argument(
        "--ebay-structured-raw-page-id",
        type=int,
        default=None,
        help=(
            "Process this exact structured eBay raw.page ID and "
            "prohibit browser fallback."
        ),
    )
    parser.add_argument(
        "--expected-database-name",
        default=os.environ.get(
            "AUCTION_EXPECTED_DATABASE_NAME",
            DEFAULT_EXPECTED_DATABASE_NAME,
        ),
    )
    parser.add_argument(
        "--expected-database-user",
        default=os.environ.get(
            "AUCTION_EXPECTED_DATABASE_USER",
            DEFAULT_EXPECTED_DATABASE_USER,
        ),
    )
    return parser.parse_args()


def normalize_psycopg_url(database_url: str) -> str:
    """Convert a SQLAlchemy URL into a Psycopg URL."""
    normalized = database_url.strip()

    for prefix in (
        "postgresql+psycopg://",
        "postgresql+psycopg2://",
    ):
        if normalized.startswith(prefix):
            return "postgresql://" + normalized[len(prefix) :]

    return normalized


def sqlalchemy_url(database_url: str) -> str:
    """Return a SQLAlchemy Psycopg URL."""
    normalized = database_url.strip()

    if normalized.startswith("postgresql://"):
        return (
            "postgresql+psycopg://"
            + normalized[len("postgresql://") :]
        )

    return normalized


def write_json_atomic(
    path: Path,
    payload: dict[str, Any],
) -> None:
    """Write JSON atomically."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")

    temporary.write_text(
        json.dumps(
            payload,
            indent=2,
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def configure_logging(log_path: Path) -> logging.Logger:
    """Configure console and file logging."""
    log_path.parent.mkdir(parents=True, exist_ok=True)

    logger = logging.getLogger("latest-auction-refresh")
    logger.setLevel(logging.INFO)
    logger.handlers.clear()

    formatter = logging.Formatter("%(message)s")

    file_handler = logging.FileHandler(
        log_path,
        encoding="utf-8",
    )
    file_handler.setFormatter(formatter)

    console_handler = logging.StreamHandler(
        sys.stdout
    )
    console_handler.setFormatter(formatter)

    logger.addHandler(file_handler)
    logger.addHandler(console_handler)
    return logger


def set_marketplace_diagnostic(
    status: dict[str, Any],
    marketplace: str,
    **values: Any,
) -> None:
    """Persist diagnostics under one marketplace without cross-source leakage."""
    diagnostics = status.setdefault(
        "marketplace_diagnostics",
        {},
    )

    if not isinstance(
        diagnostics,
        dict,
    ):
        diagnostics = {}
        status["marketplace_diagnostics"] = diagnostics

    existing = diagnostics.get(
        marketplace,
        {},
    )

    if not isinstance(
        existing,
        dict,
    ):
        existing = {}

    existing.update(
        values
    )

    diagnostics[
        marketplace
    ] = existing


def bounded_command_output(
    output: str,
    *,
    line_limit: int = 40,
    character_limit: int = 6000,
) -> str:
    """Return a bounded child-process output tail for durable diagnostics."""
    lines = [
        line.rstrip()
        for line in output.splitlines()
        if line.strip()
    ]

    return "\n".join(
        lines[-line_limit:]
    )[-character_limit:]


def emit_source_state(
    logger: logging.Logger,
    source: str,
    state: str,
    *,
    status_file: Path | None = None,
    status: dict[str, Any] | None = None,
) -> None:
    """Emit and persist one marketplace lifecycle event."""

    source_keys = {
        "Buyee": "buyee",
        "eBay": "ebay",
        "Gripsweat": "gripsweat",
        "Yahoo Auctions": "yahoo_auction",
        "Yahoo フリマ": "yahoo_fleamarket",
    }
    allowed_states = {
        "running",
        "done",
        "unavailable",
        "failed",
        "skipped",
        "rate_limited",
        "awaiting_handoff",
        "authentication_required",
    }

    if source not in source_keys:
        raise ValueError(
            f"Unsupported marketplace source: {source!r}"
        )

    if state not in allowed_states:
        raise ValueError(
            f"Unsupported marketplace state: {state!r}"
        )

    logger.info(
        "AUCTION_SOURCE_STATE source=%s state=%s",
        source,
        state,
    )

    if status_file is None or status is None:
        return

    source_key = source_keys[source]
    now = datetime.now(
        timezone.utc
    ).isoformat()

    if (
        source_key == "buyee"
        and state == "running"
    ):
        status["marketplace_states"] = {
            "buyee": "running",
            "ebay": "waiting",
            "gripsweat": "waiting",
            "yahoo_auction": "waiting",
            "yahoo_fleamarket": "waiting",
        }
        status["marketplace_timing"] = {
            "buyee": {
                "started_at": now,
            },
            "ebay": {},
            "gripsweat": {},
            "yahoo_auction": {},
            "yahoo_fleamarket": {},
        }
    else:
        marketplace_states = status.setdefault(
            "marketplace_states",
            {
                "buyee": "waiting",
                "ebay": "waiting",
                "gripsweat": "waiting",
                "yahoo_auction": "waiting",
                "yahoo_fleamarket": "waiting",
            },
        )
        marketplace_states[
            source_key
        ] = state

        timing = status.setdefault(
            "marketplace_timing",
            {},
        )
        source_timing = timing.setdefault(
            source_key,
            {},
        )

        if state == "running":
            source_timing[
                "started_at"
            ] = now
            source_timing.pop(
                "finished_at",
                None,
            )
        else:
            source_timing[
                "finished_at"
            ] = now

    status["current_marketplace"] = source_key
    status["current_marketplace_state"] = state
    status["updated_at"] = now

    write_json_atomic(
        status_file,
        status,
    )

    marketplace_diagnostics = status.get(
        "marketplace_diagnostics",
        {},
    )

    if not isinstance(
        marketplace_diagnostics,
        dict,
    ):
        marketplace_diagnostics = {}

    source_diagnostic = marketplace_diagnostics.get(
        source_key,
        {},
    )

    if not isinstance(
        source_diagnostic,
        dict,
    ):
        source_diagnostic = {}

    diagnostic = dict(
        source_diagnostic
    )

    diagnostic[
        "message"
    ] = str(
        source_diagnostic.get(
            "message",
            "",
        )
        or ""
    )
    diagnostic[
        "source_state"
    ] = status.get(
        f"{source_key}_source_state"
    )
    diagnostic[
        "runtime_semantics"
    ] = status.get(
        f"{source_key}_runtime_semantics"
    )

    if source_key == "buyee":
        diagnostic[
            "verifier_exit_code"
        ] = status.get(
            "buyee_verifier_exit_code"
        )

    logger.info(
        "AUCTION_SOURCE_DIAGNOSTIC source=%s payload=%s",
        source,
        json.dumps(
            diagnostic,
            sort_keys=True,
            separators=(
                ",",
                ":",
            ),
        ),
    )



def run_discogs_identity_pass(
    *,
    logger: logging.Logger,
    status_file: Path,
    status: dict[str, Any],
) -> None:
    """Fill Discogs identities after marketplaces finish. Never a review popup.

    Scraped titles, catalogs, and photos drive Discogs search for unmatched
    and Need-a-decision sales so the operator can pick or auto-fill.
    """
    status.update(
        {
            "phase": "Matching new listings",
            "message": "Filling Discogs identities for new sales.",
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
    )
    write_json_atomic(status_file, status)
    print("AUCTION_IDENTITY_FILL starting", flush=True)
    try:
        stats = fill_unmatched_identities(
            warehouse_engine,
            retune=False,
            since=datetime.now(timezone.utc) - timedelta(hours=12),
        )
    except Exception:
        logger.exception("Discogs identity fill failed")
        status["identity_fill"] = {
            "error": True,
            "caption": "Identity fill did not finish",
        }
        write_json_atomic(status_file, status)
        print("AUCTION_IDENTITY_FILL failed", flush=True)
        return

    logger.info(
        "Discogs identity fill filled_auto=%s needs_review=%s unmatched=%s searches=%s",
        stats.filled_auto,
        stats.needs_review,
        stats.unmatched,
        stats.searched,
    )
    print(f"AUCTION_IDENTITY_FILL {stats.caption()}", flush=True)
    status["identity_fill"] = {
        "filled_auto": stats.filled_auto,
        "filled_manual": stats.filled_manual,
        "needs_review": stats.needs_review,
        "unmatched": stats.unmatched,
        "searched": stats.searched,
        "reused": stats.reused,
        "caption": stats.caption(),
        "stopped_reason": stats.stopped_reason,
    }
    write_json_atomic(status_file, status)


def run_command(
    command: list[str],
    *,
    root: Path,
    environment: dict[str, str],
    logger: logging.Logger,
    phase: str,
    status_file: Path,
    status: dict[str, Any],
    allow_failure: bool = False,
) -> tuple[int, str]:
    """Run one command while streaming and recording its output."""
    status.update(
        {
            "state": "running",
            "phase": phase,
            "message": "Running: "
            + " ".join(command),
            "updated_at": datetime.now(
                timezone.utc
            ).isoformat(),
        }
    )
    write_json_atomic(status_file, status)

    logger.info("")
    logger.info(phase)
    logger.info("-" * len(phase))
    logger.info("Command: %s", " ".join(command))
    logger.info("")

    process = subprocess.Popen(
        command,
        cwd=root,
        env=environment,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
    )

    output_lines: list[str] = []

    assert process.stdout is not None

    for line in process.stdout:
        output_lines.append(line)
        logger.info(line.rstrip())

    return_code = process.wait()
    output = "".join(output_lines)

    if return_code != 0 and not allow_failure:
        raise CommandFailure(
            f"{phase} exited with status {return_code}."
        )

    return return_code, output



def scalar(
    connection: psycopg.Connection,
    query: str,
    parameters: tuple[Any, ...] = (),
) -> Any:
    """Return the first value from a scalar query."""
    row = connection.execute(
        query,
        parameters,
    ).fetchone()

    if row is None:
        raise RuntimeError(
            "Scalar query returned no result row."
        )

    if isinstance(row, dict):
        try:
            return next(iter(row.values()))
        except StopIteration as exc:
            raise RuntimeError(
                "Scalar query returned an empty result row."
            ) from exc

    return row[0]

def database_state(
    connection: psycopg.Connection,
) -> dict[str, int | str]:
    """Read protected warehouse counts."""
    row = connection.execute(
        """
        SELECT
            current_database() AS database_name,
            current_user AS database_user,
            COUNT(*) AS total_rows,
            COUNT(
                DISTINCT (
                    marketplace,
                    listing_id
                )
            ) AS unique_rows,
            COUNT(*) FILTER (
                WHERE marketplace = 'buyee'
            ) AS buyee_rows,
            COUNT(*) FILTER (
                WHERE marketplace = 'ebay'
            ) AS ebay_rows
        FROM warehouse.auction
        """
    ).fetchone()

    duplicates = scalar(
        connection,
        """
        SELECT COUNT(*)
        FROM (
            SELECT
                marketplace,
                listing_id
            FROM warehouse.auction
            GROUP BY
                marketplace,
                listing_id
            HAVING COUNT(*) > 1
        ) AS duplicates
        """,
    )

    gripsweat = scalar(
        connection,
        "SELECT COUNT(*) FROM warehouse.gripsweat_sale",
    )
    collectors = scalar(
        connection,
        """
        SELECT COUNT(*)
        FROM warehouse.auction AS auction
        INNER JOIN warehouse.auction_collector AS collector
          ON collector.marketplace::text = auction.marketplace::text
         AND collector.listing_id::text = auction.listing_id::text
         AND collector.account_id IS NULL
        """,
    )
    effective = scalar(
        connection,
        """
        SELECT COUNT(*)
        FROM warehouse.auction_collector_effective
        """,
    )
    review = scalar(
        connection,
        """
        SELECT COUNT(*)
        FROM warehouse.auction_collector_review
        """,
    )

    return {
        "database_name": str(row["database_name"]),
        "database_user": str(row["database_user"]),
        "total_rows": int(row["total_rows"]),
        "unique_rows": int(row["unique_rows"]),
        "buyee_rows": int(row["buyee_rows"]),
        "ebay_rows": int(row["ebay_rows"]),
        "gripsweat_rows": int(gripsweat),
        "collector_rows": int(collectors),
        "effective_rows": int(effective),
        "review_rows": int(review),
        "duplicate_groups": int(duplicates),
    }


def verify_state(
    state: dict[str, int | str],
    *,
    expected_database_name: str = DEFAULT_EXPECTED_DATABASE_NAME,
    expected_database_user: str = DEFAULT_EXPECTED_DATABASE_USER,
    require_derived_parity: bool = True,
) -> None:
    """Validate core invariants and optionally require derived-table parity."""
    expected_name = expected_database_name.strip()
    expected_user = expected_database_user.strip()

    if not expected_name:
        raise ValueError(
            "Expected database name must not be empty."
        )

    if not expected_user:
        raise ValueError(
            "Expected database user must not be empty."
        )

    if state["database_name"] != expected_name:
        raise RuntimeError(
            "Unexpected database name: "
            f"expected {expected_name!r}, "
            f"found {state['database_name']!r}."
        )

    if state["database_user"] != expected_user:
        raise RuntimeError(
            "Unexpected database user: "
            f"expected {expected_user!r}, "
            f"found {state['database_user']!r}."
        )

    if state["total_rows"] != state["unique_rows"]:
        raise RuntimeError(
            "Warehouse auction identities are not unique."
        )

    if state["duplicate_groups"] != 0:
        raise RuntimeError(
            "Duplicate marketplace/listing identities exist."
        )

    if not require_derived_parity:
        return

    if state["collector_rows"] != state["total_rows"]:
        raise RuntimeError(
            "Collector rows do not match warehouse rows."
        )

    if state["effective_rows"] != state["total_rows"]:
        raise RuntimeError(
            "Effective-view rows do not match warehouse rows."
        )

    if state["review_rows"] != state["total_rows"]:
        raise RuntimeError(
            "Review-view rows do not match warehouse rows."
        )


WAREHOUSE_COUNT_KEYS = (
    "total_rows",
    "buyee_rows",
    "ebay_rows",
    "gripsweat_rows",
)

_WAREHOUSE_DECREASE_MESSAGES = {
    "total_rows": "Warehouse row count decreased.",
    "buyee_rows": "Buyee warehouse rows decreased.",
    "ebay_rows": "eBay warehouse rows decreased.",
    "gripsweat_rows": "Gripsweat warehouse rows decreased.",
}


def reject_decreased_warehouse_counts(
    initial_state: Mapping[str, int | str],
    final_state: Mapping[str, int | str],
) -> None:
    """Fail closed when any protected warehouse count falls."""

    for key in WAREHOUSE_COUNT_KEYS:
        if int(final_state[key]) < int(initial_state[key]):
            raise RuntimeError(
                _WAREHOUSE_DECREASE_MESSAGES[key]
            )


def snapshot_auction_keys(
    connection: psycopg.Connection,
    path: Path,
) -> None:
    """Save all pre-run auction identities."""
    rows = connection.execute(
        """
        SELECT
            marketplace,
            listing_id
        FROM warehouse.auction
        ORDER BY
            marketplace,
            listing_id
        """
    ).fetchall()

    with path.open(
        "w",
        encoding="utf-8",
        newline="",
    ) as handle:
        writer = csv.writer(handle)
        writer.writerow(
            ("marketplace", "listing_id")
        )

        for row in rows:
            writer.writerow(
                (
                    row["marketplace"],
                    row["listing_id"],
                )
            )


def create_backup(
    *,
    psql_url: str,
    backup_dir: Path,
    label: str,
    logger: logging.Logger,
) -> Path:
    """Create and verify a custom PostgreSQL archive."""
    timestamp = datetime.now().strftime(
        "%Y%m%d-%H%M%S"
    )
    final_path = (
        backup_dir
        / f"{label}-{timestamp}.dump"
    )
    partial_path = final_path.with_suffix(
        ".dump.partial"
    )
    manifest_path = Path(
        str(final_path) + ".contents.txt"
    )
    checksum_path = Path(
        str(final_path) + ".sha256"
    )

    backup_dir.mkdir(parents=True, exist_ok=True)

    subprocess.run(
        [
            "pg_dump",
            "--dbname",
            psql_url,
            "--format",
            "custom",
            "--file",
            str(partial_path),
        ],
        check=True,
    )

    if not partial_path.is_file() or (
        partial_path.stat().st_size == 0
    ):
        raise RuntimeError(
            "pg_dump produced an empty archive."
        )

    with manifest_path.open(
        "w",
        encoding="utf-8",
    ) as handle:
        subprocess.run(
            [
                "pg_restore",
                "--list",
                str(partial_path),
            ],
            check=True,
            stdout=handle,
        )

    partial_path.replace(final_path)

    digest = hashlib.sha256(
        final_path.read_bytes()
    ).hexdigest()

    checksum_path.write_text(
        f"{digest}  {final_path.name}\n",
        encoding="utf-8",
    )

    os.chmod(final_path, 0o600)
    os.chmod(manifest_path, 0o600)
    os.chmod(checksum_path, 0o600)

    logger.info("")
    logger.info("Backup: %s", final_path)
    logger.info("SHA-256: %s", digest)

    return final_path


def enabled_ebay_sources(
    path: Path,
) -> list[str]:
    """Read enabled eBay source names."""
    payload = json.loads(
        path.read_text(encoding="utf-8")
    )

    if isinstance(payload, dict):
        values = payload.get("sources", payload)

        if isinstance(values, dict):
            entries = [
                dict(value, _fallback_name=key)
                for key, value in values.items()
                if isinstance(value, dict)
            ]
        elif isinstance(values, list):
            entries = values
        else:
            entries = []
    elif isinstance(payload, list):
        entries = payload
    else:
        entries = []

    names: list[str] = []

    for entry in entries:
        if not isinstance(entry, dict):
            continue

        if entry.get("enabled", True) is False:
            continue

        name = (
            entry.get("name")
            or entry.get("source")
            or entry.get("slug")
            or entry.get("_fallback_name")
        )

        if name:
            names.append(str(name))

    if not names:
        raise RuntimeError(
            "No enabled eBay source exists."
        )

    return list(dict.fromkeys(names))


def ebay_external_handoff_only(
    path: Path,
) -> bool:
    """Return whether all enabled eBay sources prohibit browser acquisition."""

    payload = json.loads(
        path.read_text(
            encoding="utf-8"
        )
    )

    if isinstance(payload, dict):
        values = payload.get(
            "sources",
            payload,
        )

        if isinstance(values, dict):
            entries = [
                dict(
                    value,
                    _fallback_name=key,
                )
                for key, value in values.items()
                if isinstance(
                    value,
                    dict,
                )
            ]

        elif isinstance(
            values,
            list,
        ):
            entries = [
                entry
                for entry in values
                if isinstance(
                    entry,
                    dict,
                )
            ]

        else:
            entries = []

    elif isinstance(
        payload,
        list,
    ):
        entries = [
            entry
            for entry in payload
            if isinstance(
                entry,
                dict,
            )
        ]

    else:
        entries = []

    enabled = [
        entry
        for entry in entries
        if entry.get(
            "enabled",
            True,
        ) is not False
    ]

    if not enabled:
        raise RuntimeError(
            "No enabled eBay source exists."
        )

    modes: set[str] = set()

    for entry in enabled:
        raw_mode = entry.get(
            "acquisition_mode",
            "browser",
        )

        mode = str(
            raw_mode
        ).strip().casefold()

        if mode not in {
            "browser",
            "external",
        }:
            name = (
                entry.get("name")
                or entry.get("source")
                or entry.get("slug")
                or entry.get("_fallback_name")
                or "unknown"
            )

            raise RuntimeError(
                "Unsupported eBay acquisition_mode "
                f"{raw_mode!r} for source {name!r}."
            )

        modes.add(
            mode
        )

    return modes == {
        "external",
    }


def ebay_local_auto_handoff_allowed(
    environment: Mapping[str, str],
) -> bool:
    """Return whether this local machine may auto-acquire external eBay."""

    if cloud_runtime_detected(environment):
        return False

    flag = str(
        environment.get(
            "AUCTION_EBAY_LOCAL_AUTO_HANDOFF",
            "",
        )
    ).strip().casefold()

    return flag in {
        "1",
        "true",
        "yes",
        "on",
    }


def first_enabled_ebay_source(
    path: Path,
) -> dict[str, Any]:
    """Return the first enabled eBay source record."""

    payload = json.loads(
        path.read_text(encoding="utf-8")
    )

    if isinstance(payload, dict):
        values = payload.get("sources", payload)

        if isinstance(values, dict):
            entries = [
                dict(value, _fallback_name=key)
                for key, value in values.items()
                if isinstance(value, dict)
            ]
        elif isinstance(values, list):
            entries = values
        else:
            entries = []
    elif isinstance(payload, list):
        entries = payload
    else:
        entries = []

    for entry in entries:
        if not isinstance(entry, dict):
            continue

        if entry.get("enabled", True) is False:
            continue

        name = (
            entry.get("name")
            or entry.get("source")
            or entry.get("slug")
            or entry.get("_fallback_name")
        )
        url = entry.get("url")

        if not name or not url:
            continue

        result = dict(entry)
        result["name"] = str(name)
        result["url"] = str(url)
        return result

    raise RuntimeError(
        "No enabled eBay source with a URL exists."
    )


def parse_structured_ebay_raw_page_id(
    output: str,
) -> int:
    """Extract the exact raw.page ID emitted by the importer."""

    matches = re.findall(
        r"^✓ Raw Page\s*:\s*(\d+)\s*$",
        output,
        flags=re.MULTILINE,
    )

    if len(matches) != 1:
        raise RuntimeError(
            "Importer did not emit exactly one raw-page ID."
        )

    raw_page_id = int(matches[0])

    if raw_page_id < 1:
        raise RuntimeError(
            "Importer emitted an invalid raw-page ID."
        )

    return raw_page_id


def emit_ebay_external_handoff_idle(
    *,
    logger: logging.Logger,
    status_file: Path,
    status: dict[str, Any],
) -> None:
    """Preserve warehouse rows when no structured eBay raw page is pending."""

    external_message = (
        "eBay acquisition is external-only; "
        "no pending structured raw-page handoff exists. "
        "eBay was not checked."
    )

    status["ebay_source_state"] = (
        "external_handoff_idle"
    )
    status["ebay_runtime_semantics"] = (
        "EBAY_EXTERNAL_HANDOFF_IDLE"
    )
    status["degraded"] = True
    status["message"] = external_message

    set_marketplace_diagnostic(
        status,
        "ebay",
        message=external_message,
        return_code=0,
        browser_acquisition_executed=False,
        ebay_request_executed=False,
        external_handoff_pending=False,
    )

    logger.info(
        ""
    )
    logger.warning(
        external_message
    )
    logger.info(
        "Existing eBay warehouse rows are preserved."
    )
    logger.info(
        "A future structured eBay raw page will be "
        "processed before this policy gate."
    )

    emit_source_state(
        logger,
        "eBay",
        "awaiting_handoff",
        status_file=status_file,
        status=status,
    )


def run_ebay_local_auto_handoff(
    *,
    root: Path,
    environment: dict[str, str],
    logger: logging.Logger,
    status_file: Path,
    status: dict[str, Any],
    psql_url: str,
    ebay_config_path: Path,
) -> None:
    """Acquire eBay through the local owner, import, then parse one raw page."""

    if cloud_runtime_detected(environment):
        raise RuntimeError(
            "Local eBay auto-handoff is not allowed on Vercel or Railway."
        )

    storage_value = str(
        environment.get(
            "AUCTION_LOCAL_EBAY_STATE_FILE",
            "",
        )
    ).strip()

    if not storage_value:
        raise RuntimeError(
            "AUCTION_LOCAL_EBAY_STATE_FILE is required for local "
            "eBay auto-handoff."
        )

    storage_state = Path(
        storage_value
    ).expanduser().resolve()

    if not storage_state.is_file():
        raise RuntimeError(
            "eBay storage-state file is missing: "
            f"{storage_state}"
        )

    socket_path = owner_socket_path(
        environment
    )
    source = first_enabled_ebay_source(
        ebay_config_path
    )
    settle_seconds = float(
        source.get(
            "wait_seconds",
            2.0,
        )
        or 2.0
    )

    artifact_dir = (
        root
        / "logs"
        / "ebay-structured"
    )
    artifact_dir.mkdir(
        parents=True,
        exist_ok=True,
    )
    timestamp = datetime.now(
        timezone.utc
    ).strftime(
        "%Y%m%dT%H%M%SZ"
    )
    artifact = artifact_dir / (
        "ebay-structured-local-auto-"
        + timestamp
        + ".json"
    )

    run_command(
        [
            sys.executable,
            "scripts/ensure_ebay_owner.py",
            "--socket-path",
            str(socket_path),
            "--storage-state",
            str(storage_state),
            "--background",
        ],
        root=root,
        environment=environment,
        logger=logger,
        phase="Ensure local eBay owner",
        status_file=status_file,
        status=status,
    )

    run_command(
        [
            sys.executable,
            "scripts/acquire_ebay_structured.py",
            "--url",
            str(source["url"]),
            "--source-name",
            str(source["name"]),
            "--owner-socket",
            str(socket_path),
            "--storage-state",
            str(storage_state),
            "--output",
            str(artifact),
            "--timeout-seconds",
            "30",
            "--settle-seconds",
            str(settle_seconds),
        ],
        root=root,
        environment=environment,
        logger=logger,
        phase="Acquire structured eBay via local owner",
        status_file=status_file,
        status=status,
    )

    _, import_output = run_command(
        [
            sys.executable,
            "scripts/import_ebay_structured.py",
            str(artifact),
            "--source-name",
            str(source["name"]),
            "--apply",
        ],
        root=root,
        environment=environment,
        logger=logger,
        phase="Import structured eBay raw page",
        status_file=status_file,
        status=status,
    )

    raw_page_id = parse_structured_ebay_raw_page_id(
        import_output
    )

    process_ebay_raw_pages(
        root=root,
        environment=environment,
        logger=logger,
        status_file=status_file,
        status=status,
        psql_url=psql_url,
        phase_label="local auto-handoff",
        raw_page_id=raw_page_id,
    )


def ebay_access_blocked(
    return_code: int,
    output: str,
) -> bool:
    """Return whether eBay blocked anonymous programmatic access."""
    if return_code == 0:
        return False

    normalized = output.casefold()

    if (
        "ebay rejected the deployed worker's request with http "
        in normalized
    ):
        return True

    blocked_signals = (
        "blocked http status 403",
        "security measure",
        "please verify yourself",
        "press and hold",
        "ebay returned an access/error page to the deployed worker",
        "captcha",
        "robot check",
        "access denied",
        "complete the security check",
        (
            "ebay unexpectedly redirected the anonymous "
            "completed-search page to sign-in"
        ),
        "ebay_crawl_phase=access_stop",
        "status=403 listing_count=0",
    )

    if any(
        signal in normalized
        for signal in blocked_signals
    ):
        return True

    screenshot_hung = (
        "page.screenshot: timeout" in normalized
        or "waiting for fonts to load" in normalized
    )
    saw_http_block = (
        "status=403" in normalized
        or "http 403" in normalized
        or "http 401" in normalized
        or "http 429" in normalized
    )
    return screenshot_hung and saw_http_block


def staging_count(
    connection: psycopg.Connection,
    marketplace: str,
) -> int:
    """Count unique staged listings for one marketplace."""
    return int(
        scalar(
            connection,
            """
            SELECT COUNT(DISTINCT listing_id)
            FROM staging.listing
            WHERE marketplace = %s
            """,
            (marketplace,),
        )
    )



def require_structured_ebay_raw_page(
    connection: psycopg.Connection,
    raw_page_id: int,
) -> None:
    """Require one exact importer-owned eBay raw.page regardless of parsed_at."""

    row = connection.execute(
        """
        SELECT id, source, url
        FROM raw.page
        WHERE id = %s
        """,
        (raw_page_id,),
    ).fetchone()
    if row is None:
        raise RuntimeError(
            f"Structured eBay raw.page {raw_page_id} does not exist."
        )
    if str(row["source"]) != "ebay" or not str(row["url"]).startswith(
        "collector://ebay/"
    ):
        raise RuntimeError(
            "Structured eBay handoff must reference collector://ebay/... raw.page."
        )


def publish_source_visibility(
    *,
    database_url: str,
    logger: logging.Logger,
    source: str,
) -> None:
    """Publish one completed marketplace into account-visible Review state."""

    from auction_etl.services.account_visibility import (
        publish_current_refresh_visibility,
    )

    marketplace = {
        "Buyee": "buyee",
        "eBay": "ebay",
        "Gripsweat": "gripsweat",
        "Yahoo Auctions": "yahoo_auction",
        "Yahoo フリマ": "yahoo_fleamarket",
    }[source]
    result = publish_current_refresh_visibility(
        database_url,
        marketplace=marketplace,
    )
    if result is None:
        return

    logger.info(
        "AUCTION_SOURCE_VISIBLE source=%s visible_count=%d visible_added=%d",
        source,
        result.visible_count,
        result.visible_added,
    )


def unparsed_external_ebay_raw_page_count(
    connection: psycopg.Connection,
) -> int:
    """Count pending raw pages created by the structured eBay importer."""
    return int(
        scalar(
            connection,
            """
            SELECT COUNT(*)
            FROM raw.page
            WHERE source = 'ebay'
              AND parsed_at IS NULL
              AND url LIKE 'collector://ebay/%%'
            """,
        )
    )


def process_ebay_raw_pages(
    *,
    root: Path,
    environment: dict[str, str],
    logger: logging.Logger,
    status_file: Path,
    status: dict[str, Any],
    psql_url: str,
    phase_label: str,
    raw_page_id: int | None = None,
) -> None:
    """Parse, normalize, validate, and safely synchronize pending eBay pages."""
    if raw_page_id is None:
        parse_command = [
            sys.executable,
            "-m",
            "auction_etl.cli.main",
            "parse",
            "source",
            "ebay",
        ]
    else:
        parse_command = [
            sys.executable,
            "-m",
            "auction_etl.cli.main",
            "parse",
            "page",
            str(raw_page_id),
        ]

    run_command(
        parse_command,
        root=root,
        environment=environment,
        logger=logger,
        phase=f"Parse eBay source {phase_label}",
        status_file=status_file,
        status=status,
    )

    run_command(
        [
            sys.executable,
            "-m",
            "auction_etl.cli.main",
            "normalize",
            "staging",
        ],
        root=root,
        environment=environment,
        logger=logger,
        phase=f"Normalize eBay source {phase_label}",
        status_file=status_file,
        status=status,
    )

    with psycopg.connect(
        psql_url,
        row_factory=dict_row,
    ) as connection:
        ebay_staged = staging_count(
            connection,
            "ebay",
        )

    if ebay_staged < 1:
        raise RuntimeError(
            "No eBay identities exist in staging."
        )

    run_command(
        [
            sys.executable,
            "-m",
            "auction_etl.cli.main",
            "sync",
            "warehouse",
            "--marketplace",
            "ebay",
            "--no-prune",
        ],
        root=root,
        environment=environment,
        logger=logger,
        phase="Safely synchronize eBay without pruning",
        status_file=status_file,
        status=status,
    )

    publish_source_visibility(
        database_url=psql_url,
        logger=logger,
        source="eBay",
    )



EBAY_KNOWN_STOP_THRESHOLD = 20

INCREMENTAL_PROGRESS_FIELDS = (
    "discovered",
    "already_known",
    "new",
    "detail_scraped",
    "detail_skipped",
    "discovery_pages",
    "consecutive_known_at_stop",
)


def _read_incremental_json(
    path: Path,
):
    """Read one runtime JSON artifact."""

    import json

    return json.loads(
        path.read_text(
            encoding="utf-8"
        )
    )


def _read_incremental_object(
    path: Path,
) -> dict[str, object]:
    """Read one runtime JSON object."""

    value = _read_incremental_json(
        path
    )

    if not isinstance(
        value,
        dict,
    ):
        raise RuntimeError(
            f"Expected JSON object: {path}"
        )

    return value


def _safe_incremental_name(
    value: str,
) -> str:
    """Return a filesystem-safe source name."""

    import re

    result = re.sub(
        r"[^A-Za-z0-9_.-]+",
        "-",
        value,
    ).strip(
        "-."
    )

    return result or "source"


def _write_incremental_ids(
    path: Path,
    values: set[str] | list[str],
) -> None:
    """Write deterministic newline-delimited IDs."""

    normalized = sorted(
        {
            str(value).strip()
            for value in values
            if str(value).strip()
        }
    )

    path.write_text(
        (
            "\n".join(
                normalized
            )
            + (
                "\n"
                if normalized
                else ""
            )
        ),
        encoding="utf-8",
    )



def emit_incremental_progress(
    marketplace: str,
    counters: dict[str, int],
) -> dict[str, int]:
    """Emit canonical marketplace counters for the durable worker."""
    normalized = {
        field: max(
            0,
            int(
                counters.get(
                    field,
                    0,
                )
            ),
        )
        for field in INCREMENTAL_PROGRESS_FIELDS
    }

    logging.getLogger(
        "latest-auction-refresh"
    ).info(
        "AUCTION_SOURCE_PROGRESS source=%s payload=%s",
        marketplace,
        json.dumps(
            normalized,
            sort_keys=True,
            separators=(
                ",",
                ":",
            ),
        ),
    )

    return normalized



def _set_incremental_progress(
    status: dict[str, object],
    status_file: Path,
    marketplace: str,
    counters: dict[str, int],
) -> None:
    """Persist and emit one marketplace's counters."""
    root = status.setdefault(
        "marketplace_progress",
        {},
    )

    if not isinstance(
        root,
        dict,
    ):
        root = {}
        status[
            "marketplace_progress"
        ] = root

    normalized = emit_incremental_progress(
        marketplace,
        counters,
    )

    root[
        marketplace
    ] = normalized

    write_json_atomic(
        status_file,
        status,
    )



def _merge_incremental_progress(
    status: dict[str, object],
    status_file: Path,
    marketplace: str,
    incoming: dict[str, object],
) -> None:
    """Aggregate, persist, and emit one marketplace's counters."""
    root = status.setdefault(
        "marketplace_progress",
        {},
    )

    if not isinstance(
        root,
        dict,
    ):
        root = {}
        status[
            "marketplace_progress"
        ] = root

    current = root.get(
        marketplace
    )

    if not isinstance(
        current,
        dict,
    ):
        current = {
            field: 0
            for field in INCREMENTAL_PROGRESS_FIELDS
        }

    merged: dict[str, int] = {}

    for field in INCREMENTAL_PROGRESS_FIELDS:
        old = int(
            current.get(
                field,
                0,
            )
        )
        new = int(
            incoming.get(
                field,
                0,
            )
        )

        if (
            field
            == "consecutive_known_at_stop"
        ):
            merged[
                field
            ] = max(
                old,
                new,
            )
        else:
            merged[
                field
            ] = old + new

    root[
        marketplace
    ] = merged

    emit_incremental_progress(
        marketplace,
        merged,
    )

    write_json_atomic(
        status_file,
        status,
    )


def _incremental_identity_sequence(
    path: Path,
    field: str,
) -> list[str]:
    """Extract nested JSON identity values in encounter order."""

    if not path.is_file():
        return []

    value = _read_incremental_json(
        path
    )
    result: list[str] = []

    def visit(
        node,
    ) -> None:
        if isinstance(
            node,
            dict,
        ):
            raw = node.get(
                field
            )

            if raw is not None:
                normalized = str(
                    raw
                ).strip()

                if normalized:
                    result.append(
                        normalized
                    )

            for child in node.values():
                visit(
                    child
                )

        elif isinstance(
            node,
            list,
        ):
            for child in node:
                visit(
                    child
                )

    visit(
        value
    )

    return result


def _incremental_unique(
    values: list[str],
) -> list[str]:
    """De-duplicate without changing discovery order."""

    seen: set[str] = set()
    result: list[str] = []

    for value in values:
        if value in seen:
            continue

        seen.add(
            value
        )
        result.append(
            value
        )

    return result


def _incremental_window_is_fully_known(
    values: list[str],
    known: set[str],
) -> bool:
    """Return whether a nonempty discovery window contains only known IDs."""

    unique = _incremental_unique(values)
    return bool(unique) and all(value in known for value in unique)


def _incremental_trailing_known(
    values: list[str],
    known: set[str],
) -> int:
    """Count trailing warehouse-known IDs."""

    count = 0

    for value in reversed(
        values
    ):
        if value not in known:
            break

        count += 1

    return count


def _incremental_page_count(
    path: Path,
) -> int:
    """Count discovery page records in nested JSON."""

    if not path.is_file():
        return 0

    value = _read_incremental_json(
        path
    )
    count = 0

    def visit(
        node,
    ) -> None:
        nonlocal count

        if isinstance(
            node,
            dict,
        ):
            if (
                "page_number"
                in node
                and isinstance(
                    node.get(
                        "items"
                    ),
                    list,
                )
            ):
                count += 1

            for child in node.values():
                visit(
                    child
                )

        elif isinstance(
            node,
            list,
        ):
            for child in node:
                visit(
                    child
                )

    visit(
        value
    )

    return count


def _incremental_result_count(
    path: Path,
) -> int:
    """Count detail result rows."""

    if not path.is_file():
        return 0

    value = _read_incremental_json(
        path
    )

    return (
        len(
            value
        )
        if isinstance(
            value,
            list,
        )
        else 0
    )


def _incremental_detail_result_counts(
    path: Path,
) -> tuple[int, int]:
    """Return complete and incomplete Gripsweat detail-result counts."""
    if not path.is_file():
        return (
            0,
            0,
        )

    value = _read_incremental_json(
        path
    )

    if not isinstance(
        value,
        list,
    ):
        return (
            0,
            0,
        )

    complete = sum(
        1
        for item in value
        if (
            isinstance(
                item,
                dict,
            )
            and bool(
                item.get(
                    "complete",
                    False,
                )
            )
        )
    )

    return (
        complete,
        len(value) - complete,
    )


def _gripsweat_new_detail_item_ids(
    rows: list[dict[str, Any]],
    new_item_keys: set[str],
) -> list[str]:
    """Return detail IDs belonging only to genuinely new stable identities."""

    result: set[str] = set()

    for row in rows:
        raw_key = row.get(
            "gripsweat_item_key"
        )
        raw_item_id = row.get(
            "gripsweat_item_id"
        )

        if (
            raw_key is None
            or raw_item_id is None
        ):
            continue

        item_key = str(
            raw_key
        ).strip()

        item_id = str(
            raw_item_id
        ).strip()

        if (
            not item_key
            or item_key not in new_item_keys
            or not item_id
        ):
            continue

        result.add(
            item_id
        )

    return sorted(
        result
    )


def build_child_environment(
    *,
    database_url: str,
    expected_database_name: str,
    expected_database_user: str,
) -> dict[str, str]:
    """Build the environment shared by refresh child processes."""
    environment = os.environ.copy()
    environment["DATABASE_URL"] = database_url
    environment["AUCTION_EXPECTED_DATABASE_NAME"] = (
        expected_database_name
    )
    environment["AUCTION_EXPECTED_DATABASE_USER"] = (
        expected_database_user
    )
    environment.pop("DOCKER_HOST", None)
    environment.pop("DOCKER_CONTEXT", None)
    environment.pop("PGOPTIONS", None)
    return environment


def main() -> int:
    """Run a complete safe all-source refresh."""
    from auction_etl.services.artist_tracking import prepare_runtime_marketplace_configs
    runtime_configs = (
        prepare_runtime_marketplace_configs()
    )

    ebay_config_path = Path(
        runtime_configs["ebay"]
    ).resolve()

    gripsweat_config_path = Path(
        runtime_configs["gripsweat"]
    ).resolve()
    arguments = parse_arguments()
    root = Path(__file__).resolve().parents[1]

    os.environ.pop("DOCKER_HOST", None)
    os.environ.pop("DOCKER_CONTEXT", None)
    os.environ.pop("PGOPTIONS", None)

    psql_url = normalize_psycopg_url(
        arguments.database_url
    )
    sqlalchemy_database_url = sqlalchemy_url(
        arguments.database_url
    )

    timestamp = datetime.now().strftime(
        "%Y%m%d-%H%M%S"
    )
    state_root = Path(
        os.environ.get(
            "AUCTION_SOURCE_REFRESH_STATE_DIR",
            str(
                root
                / "logs"
                / "latest-refresh"
            ),
        )
    ).expanduser()

    if not state_root.is_absolute():
        state_root = (
            root
            / state_root
        )

    run_dir = (
        state_root
        / "runs"
        / timestamp
    )
    export_dir = (
        root
        / "exports"
        / "new-only"
        / timestamp
    )
    status_file = (
        state_root
        / "status.json"
    )
    lock_path = (
        state_root
        / "refresh.lock"
    )
    log_path = run_dir / "refresh.log"
    baseline_path = (
        run_dir / "auction-keys-before.csv"
    )

    run_dir.mkdir(parents=True, exist_ok=True)
    export_dir.mkdir(parents=True, exist_ok=True)
    lock_path.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    logger = configure_logging(log_path)

    status: dict[str, Any] = {
        "state": "starting",
        "phase": "preflight",
        "message": "Starting protected auction refresh.",
        "pid": os.getpid(),
        "started_at": datetime.now(
            timezone.utc
        ).isoformat(),
        "updated_at": datetime.now(
            timezone.utc
        ).isoformat(),
        "run_dir": str(run_dir),
        "export_dir": str(export_dir),
        "log_path": str(log_path),
        "authentication_required": False,
    }
    write_json_atomic(status_file, status)

    lock_handle = lock_path.open("w")

    try:
        fcntl.flock(
            lock_handle.fileno(),
            fcntl.LOCK_EX | fcntl.LOCK_NB,
        )
    except BlockingIOError:
        status.update(
            {
                "state": "failed",
                "message": (
                    "Another auction refresh is already running."
                ),
                "finished_at": datetime.now(
                    timezone.utc
                ).isoformat(),
            }
        )
        write_json_atomic(status_file, status)
        return 1

    environment = build_child_environment(
        database_url=sqlalchemy_database_url,
        expected_database_name=(
            arguments.expected_database_name
        ),
        expected_database_user=(
            arguments.expected_database_user
        ),
    )

    required_paths = (
        root / "scripts" / "verify_buyee_session.py",
        root / "scripts" / "ensure_buyee_owner.py",
        root / "scripts" / "run_buyee_owner.py",
        root / "scripts" / "run_buyee_owner_job.py",
        root / "scripts" / "ensure_ebay_owner.py",
        root / "scripts" / "run_ebay_owner.py",
        root / "scripts" / "acquire_ebay_structured.py",
        root / "scripts" / "import_ebay_structured.py",
        root / "scripts" / "inspect_recent_ingestion.py",
        root / "scripts" / "crawl_buyee_live_details.py",
        root / "scripts" / "crawl_buyee_http_details.py",
        root / "scripts" / "crawl_buyee_public_sources.py",
        root / "config" / "buyee_sources.json",
        root / "scripts" / "crawl_ebay_sources.py",
        root / "scripts" / "crawl_ebay_item_specifics.py",
        root / "scripts" / "setup_gripsweat_schema.py",
        root / "scripts" / "probe_gripsweat.py",
        root / "scripts" / "import_gripsweat_probe.py",
        root / "scripts" / "audit_gripsweat_pagination.py",
        root
        / "scripts"
        / "import_gripsweat_pagination_audit.py",
        root / "scripts" / "enrich_gripsweat_details.py",
        root / "scripts" / "collector_features.py",
        root / "scripts" / "reclassify_collector.py",
        ebay_config_path,
        gripsweat_config_path,
    )

    try:
        logger.info(
            "Auction ETL safe latest-data refresh"
        )
        logger.info(
            "===================================="
        )
        logger.info("Run: %s", run_dir)
        logger.info(
            "No Docker or Colima command will run."
        )

        for path in required_paths:
            if not path.is_file():
                raise RuntimeError(
                    f"Required file is missing: {path}"
                )

        with psycopg.connect(
            psql_url,
            row_factory=dict_row,
        ) as connection:
            initial_state = database_state(connection)
            verify_state(
                initial_state,
                expected_database_name=(
                    arguments.expected_database_name
                ),
                expected_database_user=(
                    arguments.expected_database_user
                ),
                require_derived_parity=False,
            )

            buyee_listing_ids_before = {
                str(row["listing_id"])
                for row in connection.execute(
                    """
                    SELECT listing_id
                    FROM warehouse.auction
                    WHERE marketplace = %s
                    """,
                    ("buyee",),
                ).fetchall()
            }


            ebay_listing_ids_before = {
                str(
                    row[
                        "listing_id"
                    ]
                )
                for row
                in connection.execute(
                    """
                    SELECT listing_id
                    FROM warehouse.auction
                    WHERE marketplace = %s
                    """,
                    (
                        "ebay",
                    ),
                ).fetchall()
            }

            snapshot_auction_keys(
                connection,
                baseline_path,
            )

        logger.info("")
        logger.info("Initial state")
        logger.info("-------------")
        logger.info(
            json.dumps(
                initial_state,
                indent=2,
                sort_keys=True,
            )
        )

        help_status, help_output = run_command(
            [
                sys.executable,
                "-m",
                "auction_etl.cli.main",
                "sync",
                "warehouse",
                "--help",
            ],
            root=root,
            environment=environment,
            logger=logger,
            phase="Validate safe warehouse synchronization",
            status_file=status_file,
            status=status,
            allow_failure=True,
        )

        if help_status != 0 or (
            "--no-prune" not in help_output
        ):
            raise RuntimeError(
                "The safe --no-prune warehouse interface "
                "is unavailable."
            )

        if arguments.skip_buyee:
            emit_source_state(
                logger,
                "Buyee",
                "skipped",
                status_file=status_file,
                status=status,
            )
            buyee_available = False
            status["buyee_source_state"] = "skipped"
            status["buyee_runtime_semantics"] = (
                "BUYEE_SKIPPED_OPTIONAL"
            )
            status["message"] = (
                "Buyee skipped; Yahoo JP is the Japan comps path."
            )
            write_json_atomic(
                status_file,
                status,
            )
        else:
            emit_source_state(
                logger,
                "Buyee",
                "running",
                status_file=status_file,
                status=status,
            )


            buyee_owner_socket = Path(

                environment.get(

                    "AUCTION_BUYEE_OWNER_SOCKET",

                    str(

                        Path.home()

                        / ".auction-etl"

                        / "runtime"

                        / "buyee-owner"

                        / "owner.sock"

                    ),

                )

            ).expanduser().resolve()



            environment["AUCTION_BUYEE_PROFILE"] = (

                arguments.buyee_profile

            )



            default_buyee_profile_dir = (

                root

                / "profiles"

                / arguments.buyee_profile

            ).resolve()



            buyee_profile_dir = Path(

                environment.get(

                    "AUCTION_BUYEE_PROFILE_DIR",

                    str(

                        default_buyee_profile_dir

                    ),

                )

            ).expanduser()



            if not buyee_profile_dir.is_absolute():

                buyee_profile_dir = (

                    root

                    / buyee_profile_dir

                )



            buyee_profile_dir = (

                buyee_profile_dir.resolve()

            )



            buyee_profile_dir.mkdir(

                parents=True,

                exist_ok=True,

            )



            environment[

                "AUCTION_BUYEE_PROFILE_DIR"

            ] = str(

                buyee_profile_dir

            )



            configured_buyee_storage_state = (

                environment.get(

                    "AUCTION_BUYEE_STORAGE_STATE",

                    "",

                ).strip()

                or environment.get(

                    "BUYEE_STORAGE_STATE_FILE",

                    "",

                ).strip()

            )



            if configured_buyee_storage_state:

                buyee_storage_state = Path(

                    configured_buyee_storage_state

                ).expanduser()

            else:

                buyee_storage_state = (

                    buyee_profile_dir

                    / ".auction-etl"

                    / "private"

                    / "buyee-storage-state.json"

                )



            if not buyee_storage_state.is_absolute():

                buyee_storage_state = (

                    root

                    / buyee_storage_state

                )



            buyee_storage_state = (

                buyee_storage_state.resolve()

            )



            buyee_storage_state.parent.mkdir(

                parents=True,

                exist_ok=True,

            )



            environment[

                "AUCTION_BUYEE_STORAGE_STATE"

            ] = str(

                buyee_storage_state

            )



            environment[

                "BUYEE_STORAGE_STATE_FILE"

            ] = str(

                buyee_storage_state

            )



            environment["AUCTION_BUYEE_OWNER_SOCKET"] = str(

                buyee_owner_socket

            )

            environment.pop(

                "AUCTION_BUYEE_CDP_URL",

                None,

            )



            run_command(

                [

                    sys.executable,

                    "scripts/ensure_buyee_owner.py",

                    "--profile-dir",

                    str(

                        buyee_profile_dir

                    ),

                    "--socket-path",

                    str(

                        buyee_owner_socket

                    ),

                    "--timeout-seconds",

                    "60",

                ],

                root=root,

                environment=environment,

                logger=logger,

                phase="Ensure reusable Buyee browser owner",

                status_file=status_file,

                status=status,

            )

            logger.info(

                "Buyee browser owner ready; "

                "authenticated HTTPS mode is active."

            )



            status["buyee_profile"] = (

                arguments.buyee_profile

            )

            status["buyee_owner_socket"] = str(

                buyee_owner_socket

            )

            status.pop(

                "buyee_cdp_url",

                None,

            )



            auth_status, _ = run_command(

                [

                    sys.executable,

                    "scripts/verify_buyee_session.py",

                    "--storage-state",

                    str(buyee_storage_state),

                    "--profile-dir",

                    str(

                        buyee_profile_dir

                    ),

                    "--headless",

                    "--timeout-minutes",

                    "1",

                    "--evidence-dir",

                    str(run_dir / "buyee-auth-check"),

                ],

                root=root,

                environment=environment,

                logger=logger,

                phase="Verify reusable Buyee HTTPS authentication",

                status_file=status_file,

                status=status,

                allow_failure=True,

            )



            status["buyee_verifier_exit_code"] = auth_status

            status["authentication_required"] = False

            status["degraded"] = False



            if auth_status == BUYEE_AUTHENTICATION_REQUIRED_EXIT_CODE:

                logger.info(

                    "Saved Buyee session needs sign-in. "

                    "Opening the Buyee profile for 10 minutes."

                )

                headed_status, _headed_output = run_command(

                    [

                        sys.executable,

                        "scripts/verify_buyee_session.py",

                        "--storage-state",

                        str(buyee_storage_state),

                        "--profile-dir",

                        str(buyee_profile_dir),

                        "--skip-http-preflight",

                        "--timeout-minutes",

                        "10",

                        "--evidence-dir",

                        str(run_dir / "buyee-sign-in"),

                    ],

                    root=root,

                    environment=environment,

                    logger=logger,

                    phase="Open Buyee so the saved profile can be signed in",

                    status_file=status_file,

                    status=status,

                    allow_failure=True,

                )

                status["buyee_sign_in_exit_code"] = headed_status

                if headed_status == 0:

                    auth_status = 0

                    status["buyee_verifier_exit_code"] = 0

                    status["message"] = (

                        "Buyee sign-in was saved. Continuing the Buyee crawl."

                    )



            if (

                auth_status

                == BUYEE_ACCESS_BLOCKED_EXIT_CODE

            ):

                # Cookie-only HTTPS often gets AWS WAF (expired aws-waf-token).

                # The headed owner can clear the challenge, rewrite storage

                # state, and make Buyee available again without marking the

                # marketplace unavailable.

                recover_message = (

                    "Buyee signed-in session needs a reconnect. "

                    "Opening the saved Buyee browser profile…"

                )

                status["phase"] = (

                    "Reconnect Buyee signed-in session"

                )

                status["message"] = recover_message

                status["buyee_source_state"] = (

                    "reconnecting"

                )

                status["buyee_runtime_semantics"] = (

                    "BUYEE_SESSION_RECONNECT"

                )

                set_marketplace_diagnostic(

                    status,

                    "buyee",

                    message=recover_message,

                    return_code=(

                        BUYEE_ACCESS_BLOCKED_EXIT_CODE

                    ),

                )

                write_json_atomic(

                    status_file,

                    status,

                )

                logger.info(

                    "Buyee HTTPS access is blocked (likely WAF). "

                    "Recovering through the headed Buyee owner."

                )

                (

                    waf_recover_status,

                    _waf_recover_output,

                ) = run_command(

                    [

                        sys.executable,

                        "scripts/run_buyee_owner_job.py",

                        "verify_closed_watchlist",

                        "--socket-path",

                        str(

                            buyee_owner_socket

                        ),

                        "--timeout-seconds",

                        "180",

                        "--",

                        "--storage-state",

                        str(

                            buyee_storage_state

                        ),

                        "--profile-dir",

                        str(

                            buyee_profile_dir

                        ),

                        "--skip-http-preflight",

                        "--timeout-minutes",

                        "3",

                        "--evidence-dir",

                        str(

                            run_dir

                            / "buyee-waf-recover"

                        ),

                    ],

                    root=root,

                    environment=environment,

                    logger=logger,

                    phase=(

                        "Reconnect Buyee signed-in session"

                    ),

                    status_file=status_file,

                    status=status,

                    allow_failure=True,

                )

                status[

                    "buyee_waf_recover_exit_code"

                ] = waf_recover_status

                if waf_recover_status == 0:

                    auth_status = 0

                    status[

                        "buyee_verifier_exit_code"

                    ] = 0

                    status["message"] = (

                        "Buyee signed-in session reconnected. "

                        "Continuing Buyee refresh."

                    )

                elif (

                    waf_recover_status

                    == BUYEE_AUTHENTICATION_REQUIRED_EXIT_CODE

                ):

                    sign_in_message = (

                        "Buyee needs you to sign in. "

                        "Use the opened Buyee browser window "

                        "(about 8 minutes)."

                    )

                    status["phase"] = (

                        "Sign in to Buyee"

                    )

                    status["message"] = (

                        sign_in_message

                    )

                    write_json_atomic(

                        status_file,

                        status,

                    )

                    logger.info(

                        "Buyee owner recovery needs sign-in. "

                        "Opening the Buyee profile for 8 minutes."

                    )

                    (

                        headed_status,

                        _headed_output,

                    ) = run_command(

                        [

                            sys.executable,

                            "scripts/verify_buyee_session.py",

                            "--storage-state",

                            str(

                                buyee_storage_state

                            ),

                            "--profile-dir",

                            str(

                                buyee_profile_dir

                            ),

                            "--skip-http-preflight",

                            "--timeout-minutes",

                            "10",

                            "--evidence-dir",

                            str(

                                run_dir

                                / "buyee-waf-sign-in"

                            ),

                        ],

                        root=root,

                        environment=environment,

                        logger=logger,

                        phase=(

                            "Open Buyee so WAF recovery can complete "

                            "sign-in (up to 10 minutes)"

                        ),

                        status_file=status_file,

                        status=status,

                        allow_failure=True,

                    )

                    status[

                        "buyee_sign_in_exit_code"

                    ] = headed_status

                    if headed_status == 0:

                        auth_status = 0

                        status[

                            "buyee_verifier_exit_code"

                        ] = 0

                        status["message"] = (

                            "Buyee sign-in after WAF recovery was saved. "

                            "Continuing the Buyee crawl."

                        )

                    else:

                        auth_status = (

                            BUYEE_AUTHENTICATION_REQUIRED_EXIT_CODE

                        )



            buyee_available = auth_status == 0



            if auth_status == 0:

                status["buyee_source_state"] = "available"

                status["buyee_runtime_semantics"] = (

                    BUYEE_SOURCE_AVAILABLE

                )

            elif (

                auth_status

                == BUYEE_AUTHENTICATION_REQUIRED_EXIT_CODE

            ):

                status["authentication_required"] = True

                status["buyee_source_state"] = (

                    "authentication_required"

                )

                status["buyee_runtime_semantics"] = (

                    "BUYEE_AUTHENTICATION_REQUIRED"

                )



                status["degraded"] = True

                auth_message = (

                    "Buyee authentication is required; "

                    "continuing eBay and Gripsweat."

                )

                status["message"] = auth_message

                set_marketplace_diagnostic(

                    status,

                    "buyee",

                    message=auth_message,

                    return_code=auth_status,

                )

                status["updated_at"] = datetime.now(

                    timezone.utc

                ).isoformat()

                write_json_atomic(

                    status_file,

                    status,

                )

                emit_source_state(

                    logger,

                    "Buyee",

                    "authentication_required",

                    status_file=status_file,

                    status=status,

                )

            elif (

                auth_status

                == BUYEE_VERIFICATION_TIMEOUT_EXIT_CODE

            ):

                status["buyee_source_state"] = (

                    "verification_timeout"

                )

                status["buyee_runtime_semantics"] = (

                    "BUYEE_AUTHENTICATION_STATE_"

                    "INDETERMINATE_TIMEOUT"

                )



                status["degraded"] = True

                status["message"] = (

                    "Buyee authentication verification timed out; "

                    "continuing eBay and Gripsweat."

                )

                status["updated_at"] = datetime.now(

                    timezone.utc

                ).isoformat()

                write_json_atomic(

                    status_file,

                    status,

                )

                emit_source_state(

                    logger,

                    "Buyee",

                    "failed",

                    status_file=status_file,

                    status=status,

                )

            elif (

                auth_status

                == BUYEE_ACCESS_BLOCKED_EXIT_CODE

            ):

                status["buyee_source_state"] = (

                    "unavailable_access_blocked"

                )

                status["buyee_runtime_semantics"] = (

                    BUYEE_SOURCE_UNAVAILABLE_ACCESS_BLOCKED

                )

                status["degraded"] = True

                status["message"] = (

                    "Buyee programmatic access is blocked; "

                    "continuing the remaining sources."

                )

                status["updated_at"] = datetime.now(

                    timezone.utc

                ).isoformat()



                write_json_atomic(

                    status_file,

                    status,

                )



                logger.warning("")

                emit_source_state(

                    logger,

                    "Buyee",

                    "unavailable",

                    status_file=status_file,

                    status=status,

                )



                logger.warning(

                    "Buyee source unavailable: programmatic "

                    "access is blocked."

                )

                logger.warning(

                    "Skipping Buyee crawl, parse, synchronization, "

                    "and detail enrichment."

                )

                logger.warning(

                    "Continuing eBay and Gripsweat refreshes."

                )



                if arguments.require_all_sources:

                    status["message"] = (

                        "Required source Buyee is unavailable; "

                        "remaining marketplaces will still be attempted."

                    )

                    write_json_atomic(

                        status_file,

                        status,

                    )

            elif (

                auth_status

                == BUYEE_MAINTENANCE_EXIT_CODE

            ):

                status["buyee_source_state"] = (

                    "unavailable_maintenance"

                )

                status["buyee_runtime_semantics"] = (

                    BUYEE_SOURCE_UNAVAILABLE_MAINTENANCE

                )

                status["degraded"] = True

                status["message"] = (

                    "Buyee is undergoing maintenance; "

                    "continuing the remaining sources."

                )

                status["updated_at"] = datetime.now(

                    timezone.utc

                ).isoformat()



                write_json_atomic(

                    status_file,

                    status,

                )



                logger.warning("")

                emit_source_state(

                    logger,

                    "Buyee",

                    "unavailable",

                    status_file=status_file,

                    status=status,

                )



                logger.warning(

                    "Buyee source unavailable: site maintenance "

                    "was detected."

                )

                logger.warning(

                    "Skipping Buyee crawl, parse, synchronization, "

                    "and detail enrichment."

                )

                logger.warning(

                    "Continuing eBay and Gripsweat refreshes."

                )

            else:

                status["buyee_source_state"] = (

                    "verifier_error"

                )

                status["buyee_runtime_semantics"] = (

                    "BUYEE_VERIFIER_ERROR"

                )



                status["degraded"] = True

                status["message"] = (

                    "Buyee authentication verifier failed with "

                    f"unexpected exit status {auth_status}; "

                    "continuing eBay and Gripsweat."

                )

                status["updated_at"] = datetime.now(

                    timezone.utc

                ).isoformat()

                write_json_atomic(

                    status_file,

                    status,

                )

                emit_source_state(

                    logger,

                    "Buyee",

                    "failed",

                    status_file=status_file,

                    status=status,

                )



            create_backup(

                psql_url=psql_url,

                backup_dir=(

                    root

                    / "backups"

                    / "private"

                    / "postgres"

                ),

                label=(

                    "auction_warehouse-before-latest-refresh"

                ),

                logger=logger,

            )



            buyee_public_status = 0

            buyee_crawl_output = ""



            if buyee_available:

                (

                    buyee_public_status,

                    buyee_crawl_output,

                ) = run_command(

                    [

                        sys.executable,

                        "scripts/crawl_buyee_public_sources.py",

                        "--config",

                        str(

                            root

                            / "config"

                            / "buyee_sources.json"

                        ),

                        "--apply",

                    ],

                    root=root,

                    environment=environment,

                    logger=logger,

                    phase="Crawl public Buyee completed-auction sources",

                    status_file=status_file,

                    status=status,

                    allow_failure=True,

                )



            normalized_buyee_output = "\n".join(

                line.strip()

                for line in buyee_crawl_output.splitlines()

            )



            buyee_authentication_required = (

                BUYEE_PUBLIC_AUTHENTICATION_REDIRECT_MARKER

                in normalized_buyee_output

            )



            status["buyee_public_exit_code"] = (

                buyee_public_status

            )



            if (

                buyee_available

                and buyee_public_status != 0

            ):

                status["degraded"] = True

                status["updated_at"] = datetime.now(

                    timezone.utc

                ).isoformat()



                if buyee_authentication_required:

                    public_failure_message = (

                        "Public Buyee acquisition was redirected to "

                        "authentication; skipping remaining Buyee "

                        "acquisition and continuing other marketplaces."

                    )

                    status["authentication_required"] = True

                    status["buyee_source_state"] = (

                        "authentication_required"

                    )

                    status["buyee_runtime_semantics"] = (

                        "BUYEE_PUBLIC_AUTHENTICATION_REDIRECT"

                    )

                    source_state = "authentication_required"

                elif (

                    "BUYEE_PUBLIC_RESULT=ACCESS_BLOCKED"

                    in normalized_buyee_output

                ):

                    public_failure_message = (

                        "Public Buyee acquisition encountered an "

                        "access-control block; skipping remaining Buyee "

                        "acquisition and continuing other marketplaces."

                    )

                    status["buyee_source_state"] = (

                        "unavailable_access_blocked"

                    )

                    status["buyee_runtime_semantics"] = (

                        "BUYEE_PUBLIC_ACCESS_BLOCKED"

                    )

                    source_state = "unavailable"

                elif (

                    "BUYEE_PUBLIC_RESULT=NO_USABLE_RESULTS"

                    in normalized_buyee_output

                ):

                    public_failure_message = (

                        "Public Buyee acquisition produced no usable "

                        "results; skipping remaining Buyee acquisition "

                        "and continuing other marketplaces."

                    )

                    status["buyee_source_state"] = (

                        "unavailable_no_results"

                    )

                    status["buyee_runtime_semantics"] = (

                        "BUYEE_PUBLIC_NO_USABLE_RESULTS"

                    )

                    source_state = "unavailable"

                else:

                    public_failure_message = (

                        "Public Buyee acquisition failed with status "

                        f"{buyee_public_status}; skipping remaining "

                        "Buyee acquisition and continuing other "

                        "marketplaces."

                    )

                    status["buyee_source_state"] = (

                        "public_crawl_failed"

                    )

                    status["buyee_runtime_semantics"] = (

                        "BUYEE_PUBLIC_CRAWL_FAILED"

                    )

                    source_state = "failed"



                status["message"] = (

                    public_failure_message

                )



                set_marketplace_diagnostic(

                    status,

                    "buyee",

                    message=public_failure_message,

                    return_code=buyee_public_status,

                    command_output_tail=(

                        bounded_command_output(

                            buyee_crawl_output

                        )

                    ),

                )



                write_json_atomic(

                    status_file,

                    status,

                )



                emit_source_state(

                    logger,

                    "Buyee",

                    source_state,

                    status_file=status_file,

                    status=status,

                )



                logger.warning(

                    public_failure_message

                )



                buyee_available = False



            if buyee_available:

                (
                    buyee_watchlist_status,
                    buyee_crawl_output,
                ) = run_command(

                    [

                        sys.executable,

                        "scripts/crawl_buyee_http.py",

                        "--state-file",

                        environment.get(

                            "AUCTION_BUYEE_STORAGE_STATE",

                            str(buyee_storage_state),

                        ),

                        "--url",

                        BUYEE_URL,

                    ],

                    root=root,

                    environment=environment,

                    logger=logger,

                    phase="Crawl authenticated Buyee closed watchlist",

                    status_file=status_file,

                    status=status,

                    allow_failure=True,

                )



                fetched_match = re.search(

                    r"Fetched\s+(\d+)\s+page",

                    buyee_crawl_output,

                    re.IGNORECASE,

                )



                buyee_watchlist_empty = (

                    fetched_match is not None

                    and int(fetched_match.group(1)) < 1

                ) or (

                    "zero auction links"

                    in buyee_crawl_output.casefold()

                )



                if buyee_watchlist_status != 0 or buyee_watchlist_empty:

                    # HTTPS watchlist can still hit WAF even after a fresh

                    # verifier pass. Prefer the headed owner crawl before

                    # soft-failing Buyee.

                    logger.info(

                        "Buyee HTTPS closed-watchlist crawl failed; "

                        "retrying through the headed Buyee owner."

                    )

                    (

                        owner_watchlist_status,

                        owner_watchlist_output,

                    ) = run_command(

                        [

                            sys.executable,

                            "scripts/run_buyee_owner_job.py",

                            "crawl_closed_watchlist",

                            "--socket-path",

                            str(

                                buyee_owner_socket

                            ),

                            "--timeout-seconds",

                            "300",

                            "--",

                            "crawl",

                            "url",

                            BUYEE_URL,

                            "--profile",

                            buyee_profile_dir.name,

                        ],

                        root=root,

                        environment=environment,

                        logger=logger,

                        phase=(

                            "Crawl authenticated Buyee closed watchlist "

                            "through headed owner"

                        ),

                        status_file=status_file,

                        status=status,

                        allow_failure=True,

                    )

                    owner_fetched_match = re.search(

                        r"Fetched\s+(\d+)\s+page",

                        owner_watchlist_output,

                        re.IGNORECASE,

                    )

                    owner_watchlist_ok = (

                        owner_watchlist_status == 0

                        and owner_fetched_match is not None

                        and int(

                            owner_fetched_match.group(1)

                        )

                        >= 1

                    )

                    if owner_watchlist_ok:

                        buyee_watchlist_status = 0

                        buyee_crawl_output = (

                            owner_watchlist_output

                        )

                        buyee_watchlist_empty = False

                        status["message"] = (

                            "Buyee closed watchlist recovered via "

                            "headed owner crawl."

                        )

                    else:

                        buyee_watchlist_status = (

                            owner_watchlist_status

                            or buyee_watchlist_status

                        )

                        buyee_crawl_output = (

                            buyee_crawl_output

                            + "\n"

                            + owner_watchlist_output

                        )



                if buyee_watchlist_status != 0 or buyee_watchlist_empty:

                    # Buyee is optional/legacy. Empty watchlist or WAF HTML
                    # must not abort eBay / Gripsweat / Yahoo.

                    watchlist_failure_message = (

                        "Buyee authenticated watchlist crawl unavailable; "

                        "continuing with remaining marketplaces."

                    )

                    if buyee_watchlist_status != 0:

                        watchlist_failure_message = (

                            "Buyee authenticated watchlist failed "

                            f"(status {buyee_watchlist_status}); "

                            "continuing with remaining marketplaces."

                        )

                    elif buyee_watchlist_empty:

                        watchlist_failure_message = (

                            "Buyee authenticated watchlist returned "

                            "zero auction links; continuing with "

                            "remaining marketplaces."

                        )

                    status["buyee_source_state"] = "unavailable"

                    status["buyee_runtime_semantics"] = (

                        "BUYEE_WATCHLIST_UNAVAILABLE"

                    )

                    status["message"] = watchlist_failure_message

                    set_marketplace_diagnostic(

                        status,

                        "buyee",

                        message=watchlist_failure_message,

                        return_code=buyee_watchlist_status,

                        command_output_tail=(

                            bounded_command_output(

                                buyee_crawl_output

                            )

                        ),

                    )

                    write_json_atomic(

                        status_file,

                        status,

                    )

                    emit_source_state(

                        logger,

                        "Buyee",

                        "unavailable",

                        status_file=status_file,

                        status=status,

                    )

                    logger.warning(

                        watchlist_failure_message

                    )

                    buyee_available = False



                if buyee_available:

                    run_command(

                    [

                        sys.executable,

                        "-m",

                        "auction_etl.cli.main",

                        "parse",

                        "latest",

                    ],

                    root=root,

                    environment=environment,

                    logger=logger,

                    phase="Parse latest Buyee pages",

                    status_file=status_file,

                    status=status,

                )



                    run_command(

                        [

                            sys.executable,

                            "-m",

                            "auction_etl.cli.main",

                            "normalize",

                            "staging",

                        ],

                        root=root,

                        environment=environment,

                        logger=logger,

                        phase="Normalize Buyee staging",

                        status_file=status_file,

                        status=status,

                    )



                    with psycopg.connect(

                        psql_url,

                        row_factory=dict_row,

                    ) as connection:

                        buyee_staged = staging_count(

                            connection,

                            "buyee",

                        )





                        run_started = str(

                            status[

                                "started_at"

                            ]

                        )

                        buyee_discovery_pages = int(

                            scalar(

                                connection,

                                """

                                SELECT COUNT(*)

                                FROM raw.page

                                WHERE source = 'buyee'

                                  AND downloaded_at

                                      >= %s::timestamptz

                                """,

                                (

                                    run_started,

                                ),

                            )

                        )

                        buyee_discovered_count = int(

                            scalar(

                                connection,

                                """

                                SELECT COUNT(

                                    DISTINCT listing.listing_id

                                )

                                FROM staging.listing AS listing

                                JOIN raw.page AS page

                                  ON page.id

                                     = listing.raw_page_id

                                WHERE page.source = 'buyee'

                                  AND page.downloaded_at

                                      >= %s::timestamptz

                                """,

                                (

                                    run_started,

                                ),

                            )

                        )



                    if buyee_staged < 1:

                        raise RuntimeError(

                            "No Buyee identities exist in staging."

                        )



                    run_command(

                        [

                            sys.executable,

                            "-m",

                            "auction_etl.cli.main",

                            "sync",

                            "warehouse",

                            "--marketplace",

                            "buyee",

                            "--no-prune",

                        ],

                        root=root,

                        environment=environment,

                        logger=logger,

                        phase=(

                            "Safely synchronize Buyee without pruning"

                        ),

                        status_file=status_file,

                        status=status,

                    )



                    with psycopg.connect(

                        psql_url,

                        row_factory=dict_row,

                    ) as connection:

                        buyee_listing_ids_after = {

                            str(row["listing_id"])

                            for row in connection.execute(

                                """

                                SELECT listing_id

                                FROM warehouse.auction

                                WHERE marketplace = %s

                                """,

                                ("buyee",),

                            ).fetchall()

                        }

                        buyee_retry_detail_ids = sorted(

                            {

                                str(row["listing_id"])

                                for row in connection.execute(

                                    """

                                    SELECT auction.listing_id

                                    FROM warehouse.auction

                                        AS auction

                                    JOIN staging.listing

                                        AS listing

                                      ON listing.marketplace

                                         = auction.marketplace

                                     AND listing.listing_id

                                         = auction.listing_id

                                    JOIN raw.page AS page

                                      ON page.id

                                         = listing.raw_page_id

                                    LEFT JOIN warehouse.auction_detail

                                        AS detail

                                      ON detail.marketplace

                                         = auction.marketplace

                                     AND detail.listing_id

                                         = auction.listing_id

                                    WHERE auction.marketplace = %s

                                      AND page.downloaded_at

                                          >= %s::timestamptz

                                      AND (

                                        (

                                          auction.ended_at IS NULL

                                          AND auction.closing_at

                                              IS NULL

                                        )

                                        OR detail.listing_id IS NULL

                                        OR detail.detail_status

                                           IS DISTINCT FROM

                                           'complete'

                                      )

                                    """,

                                    (

                                        "buyee",

                                        str(

                                            status[

                                                "started_at"

                                            ]

                                        ),

                                    ),

                                ).fetchall()

                            }

                        )



                    buyee_new_listing_ids = sorted(

                        buyee_listing_ids_after

                        - buyee_listing_ids_before

                    )

                    buyee_detail_listing_ids = sorted(

                        set(buyee_new_listing_ids)

                        | set(buyee_retry_detail_ids)

                    )





                    buyee_new_count = len(

                        buyee_new_listing_ids

                    )



                    buyee_already_known = max(

                        0,

                        buyee_discovered_count

                        - buyee_new_count,

                    )



                    _set_incremental_progress(

                        status,

                        status_file,

                        "buyee",

                        {

                            "discovered":

                                buyee_discovered_count,

                            "already_known":

                                buyee_already_known,

                            "new":

                                buyee_new_count,

                            "detail_scraped":

                                0,

                            "detail_skipped":

                                buyee_already_known,

                            "discovery_pages":

                                buyee_discovery_pages,

                            "consecutive_known_at_stop":

                                0,

                        },

                    )



                    publish_source_visibility(

                        database_url=psql_url,

                        logger=logger,

                        source="Buyee",

                    )



                    status[

                        "buyee_new_listing_count"

                    ] = len(

                        buyee_new_listing_ids

                    )

                    status[

                        "buyee_detail_candidate_count"

                    ] = len(

                        buyee_detail_listing_ids

                    )

                    status[

                        "buyee_existing_listing_count"

                    ] = len(

                        buyee_listing_ids_before

                    )

                    status["message"] = (

                        "Buyee identity synchronization complete: "

                        f"{len(buyee_new_listing_ids)} new listing(s) "

                        "require detail enrichment."

                    )

                    status["updated_at"] = datetime.now(

                        timezone.utc

                    ).isoformat()



                    write_json_atomic(

                        status_file,

                        status,

                    )



                    logger.info("")

                    logger.info(

                        "Buyee new-only detail enrichment"

                    )

                    logger.debug(

                        "Buyee internal-owner compatibility: %s %s",

                        "scripts/run_buyee_owner_job.py",

                        "crawl_live_details",

                    )

                    logger.info(

                        "--------------------------------"

                    )

                    logger.info(

                        "Existing before refresh : %s",

                        len(

                            buyee_listing_ids_before

                        ),

                    )

                    logger.info(

                        "Warehouse after refresh : %s",

                        len(

                            buyee_listing_ids_after

                        ),

                    )

                    logger.info(

                        "New detail candidates   : %s",

                        len(

                            buyee_new_listing_ids

                        ),

                    )

                    logger.info(

                        "Retry incomplete details: %s",

                        len(

                            buyee_retry_detail_ids

                        ),

                    )

                    logger.info(

                        "Complete existing listing details are not "

                        "revisited by the normal latest refresh."

                    )



                    if (

                        (

                            buyee_new_listing_ids

                            or buyee_retry_detail_ids

                        )

                        and arguments.skip_buyee_detail

                    ):

                        logger.info(

                            "Skipping Buyee HTTPS detail and WAF fallback "

                            "for %d listing(s) (--skip-buyee-detail); "

                            "watchlist identities already upserted.",

                            len(

                                buyee_detail_listing_ids

                            ),

                        )

                        status["degraded"] = True

                        status[

                            "buyee_runtime_semantics"

                        ] = (

                            "BUYEE_DETAIL_SKIPPED"

                        )

                        write_json_atomic(

                            status_file,

                            status,

                        )

                    elif buyee_new_listing_ids or buyee_retry_detail_ids:

                        buyee_detail_command = [

                            sys.executable,

                            "scripts/crawl_buyee_http_details.py",

                            "--state-file",

                            str(

                                buyee_storage_state

                            ),

                            "--apply",

                            "--delay",

                            "2",

                            "--timeout",

                            "45",

                            "--log-dir",

                            str(

                                run_dir

                                / "buyee-details"

                            ),

                        ]



                        for listing_id in (

                            buyee_detail_listing_ids

                        ):

                            buyee_detail_command.extend(

                                [

                                    "--listing-id",

                                    listing_id,

                                ]

                            )



                        buyee_detail_status, _ = run_command(

                            buyee_detail_command,

                            root=root,

                            environment=environment,

                            logger=logger,

                            phase=(

                                "Apply new-only Buyee HTTPS "

                                "detail enrichment"

                            ),

                            status_file=status_file,

                            status=status,

                            allow_failure=True,

                        )



                        buyee_detail_summary = (

                            run_dir

                            / "buyee-details"

                            / "crawl_summary.json"

                        )



                        if not buyee_detail_summary.is_file():

                            raise RuntimeError(

                                "Buyee HTTPS detail crawler did not "

                                "produce crawl_summary.json."

                            )



                        buyee_detail_results = json.loads(

                            buyee_detail_summary.read_text(

                                encoding="utf-8",

                            )

                        )



                        if not isinstance(

                            buyee_detail_results,

                            list,

                        ):

                            raise RuntimeError(

                                "Buyee HTTPS detail summary must be an array."

                            )



                        buyee_waf_listing_ids: list[str] = []

                        buyee_non_waf_failures: list[str] = []



                        for result in buyee_detail_results:

                            if not isinstance(

                                result,

                                dict,

                            ):

                                raise RuntimeError(

                                    "Buyee HTTPS detail summary row "

                                    "must be an object."

                                )



                            if (

                                str(

                                    result.get(

                                        "detail_status",

                                        "",

                                    )

                                )

                                != "error"

                            ):

                                continue



                            listing_id = str(

                                result.get(

                                    "listing_id",

                                    "",

                                )

                            ).strip()



                            error_message = str(

                                result.get(

                                    "error_message",

                                    "",

                                )

                            )



                            if (

                                listing_id

                                and "AWS_WAF_CHALLENGE"

                                in error_message

                            ):

                                buyee_waf_listing_ids.append(

                                    listing_id

                                )

                            else:

                                buyee_non_waf_failures.append(

                                    (

                                        listing_id

                                        or "<unknown>"

                                    )

                                    + ": "

                                    + (

                                        error_message

                                        or "<missing error>"

                                    )

                                )



                        if buyee_non_waf_failures:

                            logger.warning(

                                "Buyee HTTPS detail enrichment had "

                                "non-WAF failures; continuing refresh: "

                                + " | ".join(

                                    buyee_non_waf_failures

                                )

                            )

                            status["degraded"] = True



                        if (

                            buyee_waf_listing_ids

                            and arguments.skip_buyee_detail

                        ):

                            logger.warning(

                                "Skipping Buyee WAF browser detail fallback for "

                                "%d listing(s) (--skip-buyee-detail).",

                                len(

                                    buyee_waf_listing_ids

                                ),

                            )

                            status["degraded"] = True

                            status[

                                "buyee_runtime_semantics"

                            ] = (

                                "BUYEE_DETAIL_SKIPPED_WAF"

                            )

                            status[

                                "buyee_browser_fallback_count"

                            ] = 0

                            write_json_atomic(

                                status_file,

                                status,

                            )

                        elif (

                            buyee_waf_listing_ids

                            and not arguments.skip_buyee_detail

                        ):

                            logger.warning(

                                "Buyee HTTPS detail WAF fallback: "

                                "%d listing(s) require the authenticated "

                                "persistent browser owner.",

                                len(

                                    buyee_waf_listing_ids

                                ),

                            )



                            buyee_browser_fallback_command = [

                                sys.executable,

                                "scripts/run_buyee_owner_job.py",

                                "crawl_live_details",

                                "--socket-path",

                                str(

                                    buyee_owner_socket

                                ),

                                "--timeout-seconds",

                                "600",

                                "--",

                                "--apply",

                                "--refresh",

                                "--headed",

                                "--authentication-timeout-minutes",

                                "8",

                                "--profile-dir",

                                str(

                                    buyee_profile_dir

                                ),

                                "--delay",

                                "1",

                                "--timeout",

                                "45",

                                "--log-dir",

                                str(

                                    run_dir

                                    / "buyee-details-browser-fallback"

                                ),

                            ]



                            for listing_id in (

                                buyee_waf_listing_ids

                            ):

                                buyee_browser_fallback_command.extend(

                                    [

                                        "--listing-id",

                                        listing_id,

                                    ]

                                )



                            (

                                buyee_browser_fallback_status,

                                buyee_browser_fallback_output,

                            ) = run_command(

                                buyee_browser_fallback_command,

                                root=root,

                                environment=environment,

                                logger=logger,

                                phase=(

                                    "Apply WAF-only Buyee browser "

                                    "detail fallback"

                                ),

                                status_file=status_file,

                                status=status,

                                allow_failure=True,

                            )



                            if (

                                buyee_browser_fallback_status

                                != 0

                            ):

                                partial_message = (

                                    "Buyee sales were added successfully, "

                                    "but some protected listing details "

                                    "could not be enriched. "

                                    "Continuing eBay and Gripsweat."

                                )



                                status[

                                    "buyee_runtime_semantics"

                                ] = (

                                    "BUYEE_DETAIL_ENRICHMENT_PARTIAL"

                                )



                                status[

                                    "buyee_detail_incomplete"

                                ] = len(

                                    buyee_waf_listing_ids

                                )



                                status["degraded"] = True



                                set_marketplace_diagnostic(

                                    status,

                                    "buyee",

                                    message=partial_message,

                                    return_code=(

                                        buyee_browser_fallback_status

                                    ),

                                    incomplete_details=len(

                                        buyee_waf_listing_ids

                                    ),

                                    command_output_tail=(

                                        bounded_command_output(

                                            buyee_browser_fallback_output

                                        )

                                    ),

                                )



                                logger.warning(

                                    partial_message

                                )

                            else:

                                status[

                                    "buyee_runtime_semantics"

                                ] = BUYEE_SOURCE_AVAILABLE



                            status[

                                "buyee_browser_fallback_count"

                            ] = len(

                                buyee_waf_listing_ids

                            )



                            write_json_atomic(

                                status_file,

                                status,

                            )



                        elif buyee_detail_status != 0:

                            raise RuntimeError(

                                "Buyee HTTPS detail crawler failed "

                                "without a classified WAF fallback candidate."

                            )

                    else:

                        logger.info(

                            "No new Buyee listing identities; "

                            "detail-page crawl skipped."

                        )



            if buyee_available:

                publish_source_visibility(

                    database_url=psql_url,

                    logger=logger,

                    source="Buyee",

                )

                emit_source_state(

                    logger,

                    "Buyee",

                    "done",

                    status_file=status_file,

                    status=status,

                )


        emit_source_state(
            logger,
            "eBay",
            "running",
            status_file=status_file,
            status=status,
        )

        ebay_available = True

        with psycopg.connect(
            psql_url,
            row_factory=dict_row,
        ) as connection:
            if arguments.ebay_structured_raw_page_id is not None:
                require_structured_ebay_raw_page(
                    connection,
                    arguments.ebay_structured_raw_page_id,
                )
                pending_ebay_raw_pages = 1
            else:
                pending_ebay_raw_pages = (
                    unparsed_external_ebay_raw_page_count(
                    connection
                )
                )

        if pending_ebay_raw_pages > 0:
            logger.info(
                "Using %d pending external eBay raw page(s); "
                "browser crawl skipped.",
                pending_ebay_raw_pages,
            )

            process_ebay_raw_pages(
                root=root,
                environment=environment,
                logger=logger,
                status_file=status_file,
                status=status,
                psql_url=psql_url,
                phase_label="external raw-page handoff",
                raw_page_id=arguments.ebay_structured_raw_page_id,
            )
        elif ebay_external_handoff_only(
            ebay_config_path
        ):
            if ebay_local_auto_handoff_allowed(
                environment
            ):
                run_ebay_local_auto_handoff(
                    root=root,
                    environment=environment,
                    logger=logger,
                    status_file=status_file,
                    status=status,
                    psql_url=psql_url,
                    ebay_config_path=ebay_config_path,
                )
            else:
                ebay_available = False
                emit_ebay_external_handoff_idle(
                    logger=logger,
                    status_file=status_file,
                    status=status,
                )

        else:
            default_ebay_state = (
                Path.home()
                / ".auction-etl"
                / "private"
                / "ebay-storage-state.json"
            )
            if not str(
                environment.get("AUCTION_LOCAL_EBAY_STATE_FILE", "")
            ).strip() and default_ebay_state.is_file():
                environment["AUCTION_LOCAL_EBAY_STATE_FILE"] = str(
                    default_ebay_state
                )
            ebay_incremental_stats = (
                run_dir
                / "ebay-incremental-tracked-artists.json"
            )
            tracked_ebay_sources = enabled_ebay_sources(
                ebay_config_path
            )

            ebay_owner_socket = owner_socket_path(
                environment
            )
            ensure_ebay_command = [
                sys.executable,
                "scripts/ensure_ebay_owner.py",
                "--socket-path",
                str(ebay_owner_socket),
                "--background",
                "--timeout-seconds",
                "60",
            ]
            configured_ebay_state = str(
                environment.get(
                    "AUCTION_LOCAL_EBAY_STATE_FILE",
                    "",
                )
            ).strip()
            if configured_ebay_state:
                ensure_state_path = Path(
                    configured_ebay_state
                ).expanduser().resolve()
                if ensure_state_path.is_file():
                    ensure_ebay_command.extend(
                        [
                            "--storage-state",
                            str(ensure_state_path),
                        ]
                    )

            ensure_status, ensure_output = run_command(
                ensure_ebay_command,
                root=root,
                environment=environment,
                logger=logger,
                phase="Ensure reusable eBay browser owner",
                status_file=status_file,
                status=status,
                allow_failure=True,
            )
            status["ebay_owner_socket"] = str(
                ebay_owner_socket
            )

            if ensure_status != 0:
                ebay_available = False
                failure_message = (
                    "Ensure reusable eBay browser owner "
                    f"exited with status {ensure_status}."
                )
                status["ebay_source_state"] = "failed"
                status["ebay_runtime_semantics"] = (
                    "EBAY_SOURCE_FAILED"
                )
                status["degraded"] = True
                status["message"] = failure_message
                set_marketplace_diagnostic(
                    status,
                    "ebay",
                    message=failure_message,
                    return_code=ensure_status,
                    command_output_tail=bounded_command_output(
                        ensure_output
                    ),
                )
                status["updated_at"] = datetime.now(
                    timezone.utc
                ).isoformat()
                write_json_atomic(status_file, status)
                emit_source_state(
                    logger,
                    "eBay",
                    "failed",
                    status_file=status_file,
                    status=status,
                )
                logger.warning(
                    "%s Continuing Gripsweat refresh.",
                    failure_message,
                )
            else:
                logger.info(
                    "eBay browser owner ready; "
                    "live CDP mode is active."
                )
                crawl_status, crawl_output = run_command(
                    [
                        sys.executable,
                        "scripts/run_with_process_watchdog.py",
                        "--timeout-seconds",
                        "600",
                        "--kill-grace-seconds",
                        "10",
                        "--",
                        sys.executable,
                        "scripts/crawl_ebay_sources.py",
                        "--config",
                        str(ebay_config_path),
                        "--incremental-newest-first",
                        "--known-stop-threshold",
                        str(
                            EBAY_KNOWN_STOP_THRESHOLD
                        ),
                        "--incremental-stats-file",
                        str(
                            ebay_incremental_stats
                        ),
                    ],
                    root=root,
                    environment=environment,
                    logger=logger,
                    phase=(
                        "Crawl eBay tracked artists "
                        + ", ".join(tracked_ebay_sources)
                    ),
                    status_file=status_file,
                    status=status,
                    allow_failure=True,
                )

                pages_processed_match = re.search(
                    r"Pages processed\s*:\s*(\d+)",
                    crawl_output,
                )
                pages_processed = (
                    int(pages_processed_match.group(1))
                    if pages_processed_match is not None
                    else 0
                )
                partial_ebay_crawl = (
                    crawl_status != 0
                    and pages_processed > 0
                )

                if crawl_status != 0 and not partial_ebay_crawl:
                    if ebay_access_blocked(
                        crawl_status,
                        crawl_output,
                    ):
                        ebay_available = False

                        blocked_message = (
                            "eBay programmatic access is blocked; "
                            "continuing Gripsweat refresh."
                        )
                        status["ebay_source_state"] = (
                            "unavailable_access_blocked"
                        )
                        status["ebay_runtime_semantics"] = (
                            "EBAY_SOURCE_UNAVAILABLE_ACCESS_BLOCKED"
                        )
                        status["degraded"] = True
                        status["message"] = blocked_message
                        set_marketplace_diagnostic(
                            status,
                            "ebay",
                            message=blocked_message,
                            return_code=crawl_status,
                            command_output_tail=(
                                bounded_command_output(
                                    crawl_output
                                )
                            ),
                        )
                        status["updated_at"] = datetime.now(
                            timezone.utc
                        ).isoformat()

                        write_json_atomic(
                            status_file,
                            status,
                        )

                        logger.warning("")
                        emit_source_state(
                            logger,
                            "eBay",
                            "unavailable",
                            status_file=status_file,
                            status=status,
                        )
                        logger.warning(
                            "eBay source unavailable: "
                            "programmatic access block."
                        )
                        logger.warning(
                            "Skipping eBay parse, normalization, "
                            "and warehouse synchronization."
                        )
                        logger.warning(
                            "Continuing Gripsweat refresh."
                        )
                    else:
                        ebay_available = False
                        failure_message = (
                            "Crawl eBay tracked artists "
                            f"exited with status {crawl_status}."
                        )
                        failure_output_tail = (
                            bounded_command_output(
                                crawl_output
                            )
                        )
                        status["ebay_source_state"] = "failed"
                        status["ebay_runtime_semantics"] = (
                            "EBAY_SOURCE_FAILED"
                        )
                        status["degraded"] = True
                        status["message"] = failure_message
                        set_marketplace_diagnostic(
                            status,
                            "ebay",
                            message=failure_message,
                            return_code=crawl_status,
                            command_output_tail=(
                                failure_output_tail
                            ),
                        )
                        status["updated_at"] = datetime.now(
                            timezone.utc
                        ).isoformat()

                        write_json_atomic(
                            status_file,
                            status,
                        )

                        emit_source_state(
                            logger,
                            "eBay",
                            "failed",
                            status_file=status_file,
                            status=status,
                        )
                        logger.error(
                            "%s Continuing Gripsweat refresh.",
                            failure_message,
                        )

                        if failure_output_tail:
                            logger.error(
                                "eBay child output tail:\n%s",
                                failure_output_tail,
                            )
                else:
                    if partial_ebay_crawl:
                        status["degraded"] = True
                        status["message"] = (
                            "eBay saved the sold pages that loaded. "
                            "A later page or one artist was blocked."
                        )
                    _merge_incremental_progress(
                        status,
                        status_file,
                        "ebay",
                        _read_incremental_object(
                            ebay_incremental_stats
                        ),
                    )

                    process_ebay_raw_pages(
                        root=root,
                        environment=environment,
                        logger=logger,
                        status_file=status_file,
                        status=status,
                        psql_url=psql_url,
                        phase_label="tracked artists",
                    )

        if ebay_available:
            with psycopg.connect(
                psql_url,
                row_factory=dict_row,
            ) as connection:
                ebay_listing_ids_after = {
                    str(
                        row[
                            "listing_id"
                        ]
                    )
                    for row
                    in connection.execute(
                        """
                        SELECT listing_id
                        FROM warehouse.auction
                        WHERE marketplace = %s
                        """,
                        (
                            "ebay",
                        ),
                    ).fetchall()
                }

            ebay_new_listing_ids = (
                ebay_listing_ids_after
                - ebay_listing_ids_before
            )

            ebay_new_count = len(
                ebay_new_listing_ids
            )

            progress_root = status.get(
                "marketplace_progress",
                {},
            )

            if not isinstance(
                progress_root,
                dict,
            ):
                progress_root = {}

            existing_ebay_progress = (
                progress_root.get(
                    "ebay",
                    {},
                )
            )

            if not isinstance(
                existing_ebay_progress,
                dict,
            ):
                existing_ebay_progress = {}

            ebay_discovered_count = max(
                int(
                    existing_ebay_progress.get(
                        "discovered",
                        0,
                    )
                    or 0
                ),
                ebay_new_count,
            )

            ebay_already_known = max(
                0,
                ebay_discovered_count
                - ebay_new_count,
            )

            ebay_specifics_saved = 0
            if ebay_new_listing_ids:
                logger.info("")
                logger.info(
                    "eBay new-only item specifics"
                )
                logger.info(
                    "----------------------------"
                )
                logger.info(
                    "New item pages : %s",
                    ebay_new_count,
                )
                logger.info(
                    "Existing item pages are not revisited "
                    "by the normal latest refresh."
                )
                specifics_command = [
                    sys.executable,
                    "scripts/crawl_ebay_item_specifics.py",
                    "--apply",
                    "--delay",
                    "2",
                    "--timeout",
                    "45",
                ]
                for listing_id in sorted(ebay_new_listing_ids):
                    specifics_command.extend(
                        [
                            "--listing-id",
                            listing_id,
                        ]
                    )
                _specifics_status, specifics_output = run_command(
                    specifics_command,
                    root=root,
                    environment=environment,
                    logger=logger,
                    phase=(
                        "Read new eBay item specifics"
                    ),
                    status_file=status_file,
                    status=status,
                    allow_failure=True,
                )
                specifics_match = re.search(
                    r"specifics_saved=(\d+)",
                    specifics_output,
                )
                if specifics_match:
                    ebay_specifics_saved = int(
                        specifics_match.group(1)
                    )

            _set_incremental_progress(
                status,
                status_file,
                "ebay",
                {
                    "discovered":
                        ebay_discovered_count,
                    "already_known":
                        ebay_already_known,
                    "new":
                        ebay_new_count,
                    "detail_scraped":
                        ebay_specifics_saved,
                    "detail_skipped":
                        ebay_already_known,
                    "discovery_pages":
                        int(
                            existing_ebay_progress.get(
                                "discovery_pages",
                                0,
                            )
                            or 0
                        ),
                    "consecutive_known_at_stop":
                        int(
                            existing_ebay_progress.get(
                                "consecutive_known_at_stop",
                                0,
                            )
                            or 0
                        ),
                },
            )

            publish_source_visibility(
                database_url=psql_url,
                logger=logger,
                source="eBay",
            )
            status["ebay_source_state"] = "available"
            status["ebay_runtime_semantics"] = (
                "EBAY_SOURCE_AVAILABLE"
            )

            emit_source_state(
                logger,
                "eBay",
                "done",
                status_file=status_file,
                status=status,
            )

        emit_source_state(
            logger,
            "Gripsweat",
            "running",
            status_file=status_file,
            status=status,
        )

        run_command(
            [
                sys.executable,
                "scripts/setup_gripsweat_schema.py",
            ],
            root=root,
            environment=environment,
            logger=logger,
            phase="Prepare Gripsweat schema",
            status_file=status_file,
            status=status,
        )

        with psycopg.connect(
            psql_url,
            row_factory=dict_row,
        ) as connection:
            gripsweat_before_rows = (
                connection.execute(
                    """
                    SELECT
                        gripsweat_item_key,
                        gripsweat_item_id
                    FROM warehouse.gripsweat_sale
                    """
                ).fetchall()
            )

        gripsweat_item_keys_before = {
            str(
                row[
                    "gripsweat_item_key"
                ]
            ).strip()
            for row in gripsweat_before_rows
            if row[
                "gripsweat_item_key"
            ] is not None
            and str(
                row[
                    "gripsweat_item_key"
                ]
            ).strip()
        }

        gripsweat_item_ids_before = {
            str(
                row[
                    "gripsweat_item_id"
                ]
            ).strip()
            for row in gripsweat_before_rows
            if row[
                "gripsweat_item_id"
            ] is not None
            and str(
                row[
                    "gripsweat_item_id"
                ]
            ).strip()
        }

        _set_incremental_progress(
            status,
            status_file,
            "gripsweat",
            {
                field: 0
                for field in (
                    INCREMENTAL_PROGRESS_FIELDS
                )
            },
        )

        probe_path = run_dir / "gripsweat-probe.json"
        audit_path = (
            run_dir
            / "gripsweat-pagination-audit.json"
        )

        from sqlalchemy import create_engine as create_lookback_engine

        from auction_etl.services.refresh_lookback import (
            gripsweat_sold_cutoff,
            normalize_lookback_days,
        )

        lookback_days = normalize_lookback_days(
            getattr(arguments, "lookback_days", 3)
        )
        lookback_engine = create_lookback_engine(
            sqlalchemy_database_url
        )
        try:
            with lookback_engine.connect() as lookback_connection:
                gripsweat_min_sold_at = gripsweat_sold_cutoff(
                    lookback_connection,
                    lookback_days=lookback_days,
                )
        finally:
            lookback_engine.dispose()
        if gripsweat_min_sold_at is not None:
            logger.info(
                "Gripsweat daily lookback floor: sold_at >= %s "
                "(max(sold_at) - %s day(s))",
                gripsweat_min_sold_at.isoformat(),
                lookback_days,
            )

        gripsweat_probe_command = [
            sys.executable,
            "scripts/probe_gripsweat.py",
            "--config",
            str(gripsweat_config_path),
            "--max-pages",
            "5" if gripsweat_min_sold_at is not None else "1",
            "--wait-seconds",
            "8",
            "--output",
            str(probe_path),
            "--diagnostic-dir",
            str(run_dir / "gripsweat-probe"),
        ]
        if gripsweat_min_sold_at is not None:
            gripsweat_probe_command.extend(
                [
                    "--min-sold-at",
                    gripsweat_min_sold_at.isoformat(),
                ]
            )

        (
            gripsweat_probe_status,
            gripsweat_probe_output,
        ) = run_command(
            gripsweat_probe_command,
            root=root,
            environment=environment,
            logger=logger,
            phase="Probe configured Gripsweat sources",
            status_file=status_file,
            status=status,
            allow_failure=True,
        )

        if gripsweat_probe_status != 0:
            gripsweat_probe_message = (
                "Gripsweat source probe failed with status "
                f"{gripsweat_probe_status}."
            )
            status["gripsweat_source_state"] = "failed"
            status["gripsweat_runtime_semantics"] = (
                "GRIPSWEAT_PROBE_FAILED"
            )
            status["degraded"] = True
            status["message"] = gripsweat_probe_message

            set_marketplace_diagnostic(
                status,
                "gripsweat",
                message=gripsweat_probe_message,
                return_code=gripsweat_probe_status,
                command_output_tail=(
                    bounded_command_output(
                        gripsweat_probe_output
                    )
                ),
            )

            emit_source_state(
                logger,
                "Gripsweat",
                "failed",
                status_file=status_file,
                status=status,
            )

            raise CommandFailure(
                gripsweat_probe_message
            )

        (
            gripsweat_import_status,
            gripsweat_import_output,
        ) = run_command(
            [
                sys.executable,
                "scripts/import_gripsweat_probe.py",
                "--config",
                str(gripsweat_config_path),
                "--probe",
                str(probe_path),
            ],
            root=root,
            environment=environment,
            logger=logger,
            phase="Import Gripsweat probe",
            status_file=status_file,
            status=status,
            allow_failure=True,
        )

        if gripsweat_import_status != 0:
            gripsweat_import_message = (
                "Gripsweat probe import failed with status "
                f"{gripsweat_import_status}."
            )
            status["gripsweat_source_state"] = "failed"
            status["gripsweat_runtime_semantics"] = (
                "GRIPSWEAT_IMPORT_FAILED"
            )
            status["degraded"] = True
            status["message"] = gripsweat_import_message

            set_marketplace_diagnostic(
                status,
                "gripsweat",
                message=gripsweat_import_message,
                return_code=gripsweat_import_status,
                command_output_tail=(
                    bounded_command_output(
                        gripsweat_import_output
                    )
                ),
            )

            emit_source_state(
                logger,
                "Gripsweat",
                "failed",
                status_file=status_file,
                status=status,
            )

            raise CommandFailure(
                gripsweat_import_message
            )

        publish_source_visibility(
            database_url=psql_url,
            logger=logger,
            source="Gripsweat",
        )

        gripsweat_probe_sequence = (
            _incremental_identity_sequence(
                probe_path,
                "gripsweat_item_key",
            )
        )
        gripsweat_probe_unique = (
            _incremental_unique(
                gripsweat_probe_sequence
            )
        )
        gripsweat_probe_known = sum(
            value
            in gripsweat_item_keys_before
            for value in (
                gripsweat_probe_unique
            )
        )
        gripsweat_probe_new = (
            len(
                gripsweat_probe_unique
            )
            - gripsweat_probe_known
        )
        gripsweat_probe_window_fully_known = (
            _incremental_window_is_fully_known(
                gripsweat_probe_sequence,
                gripsweat_item_keys_before,
            )
        )
        gripsweat_probe_trailing_known = (
            len(gripsweat_probe_unique)
            if gripsweat_probe_window_fully_known
            else _incremental_trailing_known(
                gripsweat_probe_sequence,
                gripsweat_item_keys_before,
            )
        )
        gripsweat_stop_after_probe = (
            gripsweat_probe_window_fully_known
        )

        _set_incremental_progress(
            status,
            status_file,
            "gripsweat",
            {
                "discovered": len(
                    gripsweat_probe_unique
                ),
                "already_known": (
                    gripsweat_probe_known
                ),
                "new": (
                    gripsweat_probe_new
                ),
                "detail_scraped": 0,
                "detail_skipped": (
                    gripsweat_probe_known
                ),
                "discovery_pages": (
                    _incremental_page_count(
                        probe_path
                    )
                ),
                "consecutive_known_at_stop": (
                    gripsweat_probe_trailing_known
                    if gripsweat_stop_after_probe
                    else 0
                ),
            },
        )

        logger.info("")
        logger.info(
            "Gripsweat incremental discovery gate"
        )
        logger.info(
            "------------------------------------"
        )
        logger.info(
            "Discovered           : %s",
            len(
                gripsweat_probe_unique
            ),
        )
        logger.info(
            "Already known        : %s",
            gripsweat_probe_known,
        )
        logger.info(
            "New                  : %s",
            gripsweat_probe_new,
        )
        logger.info(
            "Trailing known       : %s",
            gripsweat_probe_trailing_known,
        )

        logger.info(
            "Probe window all known: %s",
            "yes" if gripsweat_probe_window_fully_known else "no",
        )
        if not gripsweat_stop_after_probe:
            gripsweat_audit_command = [
                sys.executable,
                "scripts/audit_gripsweat_pagination.py",
                "--config",
                str(gripsweat_config_path),
                "--pages",
                "10",
                "--delay",
                "2",
                "--wait-seconds",
                "6",
                "--output",
                str(audit_path),
                "--diagnostics-dir",
                str(run_dir / "gripsweat-pagination"),
                "--empty-page-limit",
                "2",
            ]
            if gripsweat_min_sold_at is not None:
                gripsweat_audit_command.extend(
                    [
                        "--min-sold-at",
                        gripsweat_min_sold_at.isoformat(),
                    ]
                )
            run_command(
                gripsweat_audit_command,
                root=root,
                environment=environment,
                logger=logger,
                phase="Crawl Gripsweat pagination",
                status_file=status_file,
                status=status,
            )

            run_command(
                [
                    sys.executable,
                    "scripts/import_gripsweat_pagination_audit.py",
                    "--input",
                    str(audit_path),
                    "--dry-run",
                ],
                root=root,
                environment=environment,
                logger=logger,
                phase="Validate Gripsweat identities",
                status_file=status_file,
                status=status,
            )

            run_command(
                [
                    sys.executable,
                    "scripts/import_gripsweat_pagination_audit.py",
                    "--input",
                    str(audit_path),
                ],
                root=root,
                environment=environment,
                logger=logger,
                phase="Import Gripsweat identities",
                status_file=status_file,
                status=status,
            )

            publish_source_visibility(
                database_url=psql_url,
                logger=logger,
                source="Gripsweat",
            )

        else:
            logger.info(
                "Skipping Gripsweat pagination audit: "
                "every identity in the newest probe window "
                "is already known."
            )

        with psycopg.connect(
            psql_url,
            row_factory=dict_row,
        ) as connection:
            gripsweat_after_rows = (
                connection.execute(
                    """
                    SELECT
                        gripsweat_item_key,
                        gripsweat_item_id
                    FROM warehouse.gripsweat_sale
                    """
                ).fetchall()
            )

        gripsweat_item_keys_after = {
            str(
                row[
                    "gripsweat_item_key"
                ]
            ).strip()
            for row in gripsweat_after_rows
            if row[
                "gripsweat_item_key"
            ] is not None
            and str(
                row[
                    "gripsweat_item_key"
                ]
            ).strip()
        }

        gripsweat_item_ids_after = {
            str(
                row[
                    "gripsweat_item_id"
                ]
            ).strip()
            for row in gripsweat_after_rows
            if row[
                "gripsweat_item_id"
            ] is not None
            and str(
                row[
                    "gripsweat_item_id"
                ]
            ).strip()
        }

        gripsweat_new_item_keys = (
            gripsweat_item_keys_after
            - gripsweat_item_keys_before
        )
        gripsweat_new_item_ids = _gripsweat_new_detail_item_ids(
            gripsweat_after_rows,
            gripsweat_new_item_keys,
        )

        gripsweat_audit_sequence = (
            _incremental_identity_sequence(
                audit_path,
                "gripsweat_item_key",
            )
            if audit_path.is_file()
            else []
        )

        gripsweat_discovery_sequence = (
            gripsweat_probe_sequence
            + gripsweat_audit_sequence
        )
        gripsweat_discovered_unique = (
            _incremental_unique(
                gripsweat_discovery_sequence
            )
        )

        gripsweat_already_known = sum(
            value
            in gripsweat_item_keys_before
            for value in (
                gripsweat_discovered_unique
            )
        )

        gripsweat_stop_sequence = (
            gripsweat_audit_sequence
            or gripsweat_probe_sequence
        )

        gripsweat_consecutive_known = (
            _incremental_trailing_known(
                gripsweat_stop_sequence,
                gripsweat_item_keys_before,
            )
        )

        gripsweat_discovery_pages = (
            _incremental_page_count(
                probe_path
            )
            + (
                _incremental_page_count(
                    audit_path
                )
                if audit_path.is_file()
                else 0
            )
        )

        gripsweat_id_file = (
            run_dir
            / "gripsweat-new-item-ids.txt"
        )
        gripsweat_detail_output = (
            run_dir
            / "gripsweat-detail-apply.json"
        )

        detail_scraped = 0
        detail_incomplete = 0

        if gripsweat_new_item_ids:
            _write_incremental_ids(
                gripsweat_id_file,
                gripsweat_new_item_ids,
            )

            (
                gripsweat_detail_status,
                gripsweat_detail_command_output,
            ) = run_command(
                [
                    sys.executable,
                    "scripts/enrich_gripsweat_details.py",
                    "--apply",
                    "--allow-incomplete",
                    "--probe",
                    str(
                        probe_path
                    ),
                    "--delay",
                    "2",
                    "--wait-seconds",
                    "6",
                    "--attempts",
                    "3",
                    "--retry-delay",
                    "10",
                    "--item-id-file",
                    str(
                        gripsweat_id_file
                    ),
                    "--output",
                    str(
                        gripsweat_detail_output
                    ),
                    "--diagnostics-dir",
                    str(
                        run_dir
                        / "gripsweat-details"
                    ),
                ],
                root=root,
                environment=environment,
                logger=logger,
                phase="Apply Gripsweat detail enrichment",
                status_file=status_file,
                status=status,
                allow_failure=True,
            )

            (
                detail_scraped,
                detail_incomplete,
            ) = _incremental_detail_result_counts(
                gripsweat_detail_output
            )

            if gripsweat_detail_status != 0:
                detail_incomplete = max(
                    detail_incomplete,
                    max(
                        0,
                        len(
                            gripsweat_new_item_ids
                        )
                        - detail_scraped,
                    ),
                )

                partial_message = (
                    "Gripsweat identities were imported and published, "
                    "but secondary detail enrichment did not finish. "
                    "The marketplace import remains valid and detail "
                    "enrichment can be retried independently."
                )

                status[
                    "gripsweat_runtime_semantics"
                ] = "GRIPSWEAT_DETAIL_ENRICHMENT_PARTIAL"
                status[
                    "gripsweat_detail_incomplete"
                ] = detail_incomplete
                status["degraded"] = True

                set_marketplace_diagnostic(
                    status,
                    "gripsweat",
                    message=partial_message,
                    return_code=(
                        gripsweat_detail_status
                    ),
                    incomplete_details=(
                        detail_incomplete
                    ),
                    command_output_tail=(
                        bounded_command_output(
                            gripsweat_detail_command_output
                        )
                    ),
                )

                status["updated_at"] = datetime.now(
                    timezone.utc
                ).isoformat()

                write_json_atomic(
                    status_file,
                    status,
                )

                logger.warning(
                    partial_message
                )
        else:
            logger.info("")
            logger.info(
                "No new Gripsweat item keys in gripsweat_sale; "
                "detail-page crawl skipped. Still publishing "
                "known sales into Review (warehouse.auction)."
            )

        gripsweat_discovered_count = max(
            len(
                gripsweat_discovered_unique
            ),
            len(
                gripsweat_new_item_keys
            ),
        )

        gripsweat_new_count = len(
            gripsweat_new_item_keys
        )

        gripsweat_already_known = max(
            0,
            gripsweat_discovered_count
            - gripsweat_new_count,
        )

        _set_incremental_progress(
            status,
            status_file,
            "gripsweat",
            {
                "discovered": (
                    gripsweat_discovered_count
                ),
                "already_known": (
                    gripsweat_already_known
                ),
                "new": gripsweat_new_count,
                "detail_scraped": (
                    detail_scraped
                ),
                "detail_skipped": max(
                    0,
                    gripsweat_discovered_count
                    - detail_scraped,
                ),
                "discovery_pages": (
                    gripsweat_discovery_pages
                ),
                "consecutive_known_at_stop": (
                    gripsweat_consecutive_known
                ),
            },
        )

        logger.info("")
        logger.info(
            "Gripsweat incremental summary"
        )
        logger.info(
            "-----------------------------"
        )
        logger.info(
            "Discovered             : %s",
            gripsweat_discovered_count,
        )
        logger.info(
            "Already known          : %s",
            gripsweat_already_known,
        )
        logger.info(
            "New identities         : %s",
            len(
                gripsweat_new_item_keys
            ),
        )
        logger.info(
            "Detail pages scraped   : %s",
            detail_scraped,
        )
        logger.info(
            "Discovery pages        : %s",
            gripsweat_discovery_pages,
        )
        logger.info(
            "Consecutive known stop : %s",
            gripsweat_consecutive_known,
        )
        logger.info(
            "Incomplete details     : %s",
            detail_incomplete,
        )

        if detail_incomplete > 0:
            status[
                "gripsweat_runtime_semantics"
            ] = "GRIPSWEAT_DETAIL_ENRICHMENT_PARTIAL"
            set_marketplace_diagnostic(
                status,
                "gripsweat",
                message=(
                    "Gripsweat ingestion completed with "
                    f"{detail_incomplete} record(s) awaiting "
                    "complete detail enrichment."
                ),
                incomplete_details=(
                    detail_incomplete
                ),
            )

        from sqlalchemy import create_engine as create_gripsweat_publish_engine
        from auction_etl.services.gripsweat_publish import (
            upsert_gripsweat_auctions_for_review,
        )

        gripsweat_publish_engine = create_gripsweat_publish_engine(
            sqlalchemy_database_url
        )
        try:
            gripsweat_publish = upsert_gripsweat_auctions_for_review(
                gripsweat_publish_engine
            )
        finally:
            gripsweat_publish_engine.dispose()
        logger.info("")
        logger.info(
            "Gripsweat → Review auction rows "
            "(inserted=%s updated=%s skipped=%s)",
            gripsweat_publish.get("inserted", 0),
            gripsweat_publish.get("updated", 0),
            gripsweat_publish.get("skipped", 0),
        )

        publish_source_visibility(
            database_url=psql_url,
            logger=logger,
            source="Gripsweat",
        )
        emit_source_state(
            logger,
            "Gripsweat",
            "done",
            status_file=status_file,
            status=status,
        )

        from sqlalchemy import create_engine
        from auction_etl.services.refresh_lookback import (
            normalize_lookback_days as yahoo_lookback_days,
        )
        from auction_etl.services.yahoo_jp_ingest import (
            refresh_yahoo_marketplace_for_account,
        )

        yahoo_engine = create_engine(
            sqlalchemy_database_url
        )
        yahoo_pages = max(
            1,
            int(
                getattr(
                    arguments,
                    "yahoo_pages",
                    2,
                )
            ),
        )
        yahoo_lookback = yahoo_lookback_days(
            getattr(arguments, "lookback_days", 3)
        )

        for yahoo_label, yahoo_key in (
            ("Yahoo Auctions", "yahoo_auction"),
            ("Yahoo フリマ", "yahoo_fleamarket"),
        ):
            emit_source_state(
                logger,
                yahoo_label,
                "running",
                status_file=status_file,
                status=status,
            )
            yahoo_result = refresh_yahoo_marketplace_for_account(
                yahoo_engine,
                marketplace=yahoo_key,
                pages=yahoo_pages,
                stop_on_novelty=True,
                lookback_days=yahoo_lookback,
            )
            yahoo_state = str(
                yahoo_result.get(
                    "state",
                    "done",
                )
            )
            if yahoo_state not in {
                "done",
                "skipped",
                "rate_limited",
            }:
                yahoo_state = "done"
            _set_incremental_progress(
                status,
                status_file,
                yahoo_key,
                {
                    "discovered": int(
                        yahoo_result.get(
                            "upserted",
                            0,
                        )
                    ),
                    "already_known": int(
                        yahoo_result.get(
                            "already_known",
                            0,
                        )
                    ),
                    "new": int(
                        yahoo_result.get(
                            "new_count",
                            0,
                        )
                    ),
                    "detail_scraped": 0,
                    "detail_skipped": 0,
                    "discovery_pages": int(
                        yahoo_result.get(
                            "discovery_pages",
                            0,
                        )
                    ),
                    "consecutive_known_at_stop": 0,
                },
            )
            summary = status.setdefault(
                "summary",
                {},
            )
            marketplaces = summary.setdefault(
                "marketplaces",
                {},
            )
            marketplaces[yahoo_key] = {
                "newly_ingested": int(
                    yahoo_result.get(
                        "new_count",
                        0,
                    )
                ),
                "upserted": int(
                    yahoo_result.get(
                        "upserted",
                        0,
                    )
                ),
                "stopped_reason": yahoo_result.get(
                    "stopped_reason"
                ),
                "rate_limited": bool(
                    yahoo_result.get(
                        "rate_limited"
                    )
                ),
                "rate_limit_error": yahoo_result.get(
                    "rate_limit_error"
                ),
            }
            if yahoo_state == "rate_limited":
                rate_detail = str(
                    yahoo_result.get(
                        "rate_limit_error"
                    )
                    or ""
                ).strip()
                if not rate_detail:
                    rate_detail = (
                        "Host returned HTTP 429/503 "
                        "(temporary cooldown)."
                    )
                rate_message = (
                    f"{yahoo_label} rate limited: {rate_detail}"
                )
                set_marketplace_diagnostic(
                    status,
                    yahoo_key,
                    message=rate_message,
                    stopped_reason=yahoo_result.get(
                        "stopped_reason"
                    ),
                    discovery_pages=int(
                        yahoo_result.get(
                            "discovery_pages",
                            0,
                        )
                        or 0
                    ),
                    rate_limit_error=rate_detail,
                )
                status["message"] = rate_message
                write_json_atomic(
                    status_file,
                    status,
                )
            if yahoo_state in {
                "done",
                "skipped",
            }:
                publish_source_visibility(
                    database_url=psql_url,
                    logger=logger,
                    source=yahoo_label,
                )
            emit_source_state(
                logger,
                yahoo_label,
                yahoo_state,
                status_file=status_file,
                status=status,
            )
            logger.info(
                "Yahoo JP %s state=%s new=%s pages=%s reason=%s detail=%s",
                yahoo_key,
                yahoo_state,
                yahoo_result.get("new_count"),
                yahoo_result.get("discovery_pages"),
                yahoo_result.get("stopped_reason"),
                yahoo_result.get("rate_limit_error"),
            )

        run_discogs_identity_pass(
            logger=logger,
            status_file=status_file,
            status=status,
        )

        run_command(
            [
                sys.executable,
                "scripts/collector_features.py",
                "build",
            ],
            root=root,
            environment=environment,
            logger=logger,
            phase="Rebuild collector features",
            status_file=status_file,
            status=status,
        )

        run_command(
            [
                sys.executable,
                "scripts/reclassify_collector.py",
            ],
            root=root,
            environment=environment,
            logger=logger,
            phase="Reclassify collector values",
            status_file=status_file,
            status=status,
        )

        update_fx = (
            root / "scripts" / "update_auction_fx.py"
        )

        if update_fx.is_file():
            run_command(
                [
                    sys.executable,
                    str(update_fx),
                ],
                root=root,
                environment=environment,
                logger=logger,
                phase="Update auction FX values",
                status_file=status_file,
                status=status,
            )

        run_command(
            [
                sys.executable,
                "-m",
                "auction_etl.cli.main",
                "doctor",
                "run",
            ],
            root=root,
            environment=environment,
            logger=logger,
            phase="Run application health checks",
            status_file=status_file,
            status=status,
        )

        run_command(
            [
                sys.executable,
                "scripts/inspect_recent_ingestion.py",
                "--database-url",
                psql_url,
                "--baseline",
                str(baseline_path),
                "--output-dir",
                str(export_dir),
            ],
            root=root,
            environment=environment,
            logger=logger,
            phase="Export newly ingested auction identities",
            status_file=status_file,
            status=status,
        )

        with psycopg.connect(
            psql_url,
            row_factory=dict_row,
        ) as connection:
            final_state = database_state(connection)

        verify_state(
            final_state,
            expected_database_name=(
                arguments.expected_database_name
            ),
            expected_database_user=(
                arguments.expected_database_user
            ),
        )

        reject_decreased_warehouse_counts(
            initial_state,
            final_state,
        )

        create_backup(
            psql_url=psql_url,
            backup_dir=(
                root
                / "backups"
                / "private"
                / "postgres"
            ),
            label=(
                "auction_warehouse-after-latest-refresh"
            ),
            logger=logger,
        )

        summary_path = export_dir / "summary.json"
        summary = json.loads(
            summary_path.read_text(encoding="utf-8")
        )

        marketplace_states = status.get(
            "marketplace_states",
            {},
        )
        if not isinstance(
            marketplace_states,
            dict,
        ):
            marketplace_states = {}

        failed_marketplaces = sorted(
            marketplace
            for marketplace, source_state
            in marketplace_states.items()
            if str(source_state).casefold()
            == "failed"
        )
        unavailable_marketplaces = sorted(
            marketplace
            for marketplace, source_state
            in marketplace_states.items()
            if str(source_state).casefold()
            == "unavailable"
        )

        required_unavailable = (
            unavailable_marketplaces
            if arguments.require_all_sources
            else []
        )
        terminal_failures = sorted(
            set(
                failed_marketplaces
                + required_unavailable
            )
        )

        if terminal_failures:
            failure_message = (
                "Marketplace refresh completed all possible "
                "source attempts but did not satisfy the "
                "required source contract: "
                + ", ".join(
                    terminal_failures
                )
                + "."
            )
            status.update(
                {
                    "state": "failed",
                    "phase": "failed",
                    "message": failure_message,
                    "error": failure_message,
                    "finished_at": datetime.now(
                        timezone.utc
                    ).isoformat(),
                    "updated_at": datetime.now(
                        timezone.utc
                    ).isoformat(),
                    "initial_state": initial_state,
                    "final_state": final_state,
                    "summary": summary,
                    "failed_marketplaces":
                        failed_marketplaces,
                    "unavailable_marketplaces":
                        unavailable_marketplaces,
                }
            )
            write_json_atomic(
                status_file,
                status,
            )
            logger.error(
                failure_message
            )
            return 1

        status.update(
            {
                "state": "success",
                "phase": "completed",
                "message": (
                    "Latest auction refresh completed."
                ),
                "finished_at": datetime.now(
                    timezone.utc
                ).isoformat(),
                "updated_at": datetime.now(
                    timezone.utc
                ).isoformat(),
                "authentication_required": bool(
                    status.get(
                        "authentication_required"
                    )
                ),
                "initial_state": initial_state,
                "final_state": final_state,
                "summary": summary,
            }
        )
        write_json_atomic(status_file, status)

        if not status.get("authentication_required"):
            close_marketplace_browsers()

        logger.info("")
        logger.info("Refresh completed")
        logger.info("=================")
        logger.info(
            json.dumps(
                final_state,
                indent=2,
                sort_keys=True,
            )
        )
        logger.info("Exports: %s", export_dir)
        return 0
    except Exception as exc:
        logger.exception("Refresh failed: %s", exc)

        status.update(
            {
                "state": "failed",
                "phase": "failed",
                "message": str(exc),
                "error": str(exc),
                "finished_at": datetime.now(
                    timezone.utc
                ).isoformat(),
                "updated_at": datetime.now(
                    timezone.utc
                ).isoformat(),
            }
        )
        write_json_atomic(status_file, status)
        return 1
    finally:
        try:
            fcntl.flock(
                lock_handle.fileno(),
                fcntl.LOCK_UN,
            )
        finally:
            lock_handle.close()


if __name__ == "__main__":
    raise SystemExit(main())
