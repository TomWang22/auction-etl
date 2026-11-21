"""Local warehouse backup discovery, prune, debounce, and worker env scrub.

Used by start-local restore, rolling backups after refresh/shelf-add, and
local refresh worker spawn (strip Cursor seatbelt inheritance).
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import time
from collections.abc import Mapping
from pathlib import Path

from sqlalchemy import create_engine, text

logger = logging.getLogger(__name__)

BACKUP_DIR_PREFIX = "auction-warehouse-"
DUMP_BASENAME = "5544-auction_warehouse.dump"
DEFAULT_DEBOUNCE_SECONDS = 60.0

_SANDBOX_ENV_EXACT = frozenset(
    {
        "CURSOR_SANDBOX",
        "__CURSOR_SANDBOX_OWNED_ENV",
        "__CURSOR_SANDBOX_ENV_RESTORE",
    }
)

_SANDBOX_CACHE_KEYS = frozenset(
    {
        "GOMODCACHE",
        "PUPPETEER_CACHE_DIR",
        "PIP_CACHE_DIR",
        "NX_CACHE_DIRECTORY",
        "CYPRESS_CACHE_FOLDER",
        "CCACHE_DIR",
        "YARN_CACHE_FOLDER",
        "BUN_INSTALL_CACHE_DIR",
        "HOMEBREW_CACHE",
        "npm_config_devdir",
        "CP_HOME_DIR",
        "CONDA_PKGS_DIRS",
        "PLAYWRIGHT_BROWSERS_PATH",
        "GEM_SPEC_CACHE",
        "GRADLE_USER_HOME",
        "PNPM_STORE_PATH",
        "BUNDLE_PATH",
        "TURBO_CACHE_DIR",
        "NUGET_PACKAGES",
        "NPM_CONFIG_CACHE",
        "GOCACHE",
        "CARGO_TARGET_DIR",
        "POETRY_CACHE_DIR",
    }
)

_LAST_BACKUP_STARTED_AT: float | None = None


def sandbox_env_keys_to_strip() -> frozenset[str]:
    """Return env keys that must not leak into the local refresh worker."""

    return _SANDBOX_ENV_EXACT | _SANDBOX_CACHE_KEYS


def list_backup_dirs(base: Path) -> list[Path]:
    """Return auction-warehouse backup folders sorted by directory name."""

    root = Path(base)
    if not root.is_dir():
        return []
    dirs = [
        path
        for path in root.iterdir()
        if path.is_dir() and path.name.startswith(BACKUP_DIR_PREFIX)
    ]
    return sorted(dirs, key=lambda path: path.name)


def latest_backup_dir(base: Path) -> Path | None:
    """Return the newest backup folder, or None."""

    dirs = list_backup_dirs(base)
    if not dirs:
        return None
    return dirs[-1]


def latest_dump_path(base: Path) -> Path | None:
    """Return the newest non-empty custom-format dump path, or None."""

    folder = latest_backup_dir(base)
    if folder is None:
        return None
    dump = folder / DUMP_BASENAME
    if not dump.is_file() or dump.stat().st_size <= 0:
        return None
    return dump


def prune_old_backups(
    base: Path,
    *,
    keep: Path | None = None,
) -> list[Path]:
    """Delete all auction-warehouse backup folders except ``keep`` (or newest)."""

    dirs = list_backup_dirs(base)
    if not dirs:
        return []
    retained = Path(keep) if keep is not None else dirs[-1]
    removed: list[Path] = []
    for path in dirs:
        if path.resolve() == retained.resolve():
            continue
        shutil.rmtree(path)
        removed.append(path)
    return removed


def should_run_debounced_backup(
    now: float,
    last_started_at: float | None,
    debounce_seconds: float = DEFAULT_DEBOUNCE_SECONDS,
) -> bool:
    """Return whether enough time has passed since the last backup start."""

    if last_started_at is None:
        return True
    return (now - last_started_at) >= float(debounce_seconds)


def scrub_worker_environment(
    env: Mapping[str, str],
) -> dict[str, str]:
    """Copy env without Cursor seatbelt / sandbox cache inheritance."""

    cleaned = {
        str(key): str(value)
        for key, value in env.items()
        if str(key) not in sandbox_env_keys_to_strip()
    }
    tmp = cleaned.get("TMPDIR", "")
    if "cursor-sandbox-cache" in tmp or "CURSOR_SANDBOX" in env:
        cleaned.pop("TMPDIR", None)
    return cleaned


def warehouse_looks_empty(*, database_url: str) -> bool:
    """Return True when warehouse.auction is missing (fresh volume)."""

    engine = create_engine(str(database_url))
    try:
        with engine.connect() as connection:
            exists = connection.execute(
                text(
                    """
                    SELECT EXISTS (
                      SELECT 1
                      FROM information_schema.tables
                      WHERE table_schema = 'warehouse'
                        AND table_name = 'auction'
                    )
                    """
                )
            ).scalar()
            return not bool(exists)
    except Exception:
        return True
    finally:
        engine.dispose()


def run_warehouse_backup_best_effort(
    *,
    repo_root: Path,
    reason: str,
    debounce_seconds: float = DEFAULT_DEBOUNCE_SECONDS,
) -> bool:
    """Run the backup script; never raise into the caller UI path."""

    global _LAST_BACKUP_STARTED_AT

    now = time.monotonic()
    if not should_run_debounced_backup(
        now,
        _LAST_BACKUP_STARTED_AT,
        debounce_seconds=debounce_seconds,
    ):
        logger.info(
            "Skipping warehouse backup (%s); still inside debounce window.",
            reason,
        )
        return False

    script = Path(repo_root) / "scripts" / "backup-auction-warehouse.sh"
    if not script.is_file():
        logger.error("Warehouse backup script missing: %s", script)
        return False

    _LAST_BACKUP_STARTED_AT = now
    log_dir = Path(repo_root) / "logs" / "runtime"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / "warehouse-backup.log"
    try:
        with log_path.open("a", encoding="utf-8") as handle:
            handle.write(
                f"\n=== backup reason={reason} started={time.strftime('%Y-%m-%dT%H:%M:%S')} ===\n"
            )
            completed = subprocess.run(
                ["bash", str(script)],
                cwd=str(repo_root),
                stdout=handle,
                stderr=subprocess.STDOUT,
                check=False,
                env=os.environ.copy(),
            )
        if completed.returncode != 0:
            logger.error(
                "Warehouse backup failed (%s); see %s",
                reason,
                log_path,
            )
            return False
        backup_base = Path(repo_root) / "output" / "backups"
        keep = latest_backup_dir(backup_base)
        if keep is not None:
            prune_old_backups(backup_base, keep=keep)
        logger.info("Warehouse backup completed (%s).", reason)
        return True
    except Exception:
        logger.exception("Warehouse backup crashed (%s).", reason)
        return False
