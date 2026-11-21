"""Local warehouse backup helpers: latest dump, prune, debounce, sandbox scrub."""

from __future__ import annotations

from pathlib import Path

import pytest

from auction_etl.services.local_warehouse_backup import (
    DUMP_BASENAME,
    latest_backup_dir,
    latest_dump_path,
    list_backup_dirs,
    prune_old_backups,
    scrub_worker_environment,
    should_run_debounced_backup,
)


def _touch_dump(folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    dump = folder / DUMP_BASENAME
    dump.write_bytes(b"PGDMP")
    return dump


def test_list_and_latest_backup_dir_prefer_timestamp_dirname(
    tmp_path: Path,
) -> None:
    older = tmp_path / "auction-warehouse-20261006-195703"
    newer = tmp_path / "auction-warehouse-20261121-180000"
    _touch_dump(older)
    _touch_dump(newer)
    (tmp_path / "not-a-backup").mkdir()

    listed = list_backup_dirs(tmp_path)
    assert listed == [older, newer]
    assert latest_backup_dir(tmp_path) == newer
    assert latest_dump_path(tmp_path) == newer / DUMP_BASENAME


def test_latest_dump_path_none_when_missing_or_empty(tmp_path: Path) -> None:
    assert latest_dump_path(tmp_path) is None
    empty = tmp_path / "auction-warehouse-20261121-120000"
    empty.mkdir()
    (empty / DUMP_BASENAME).write_bytes(b"")
    assert latest_dump_path(tmp_path) is None


def test_prune_old_backups_keeps_newest_only(tmp_path: Path) -> None:
    older = tmp_path / "auction-warehouse-20261006-195703"
    newer = tmp_path / "auction-warehouse-20261121-180000"
    _touch_dump(older)
    _touch_dump(newer)

    removed = prune_old_backups(tmp_path, keep=newer)
    assert older in removed
    assert not older.exists()
    assert newer.exists()
    assert list_backup_dirs(tmp_path) == [newer]


def test_should_run_debounced_backup_window() -> None:
    assert should_run_debounced_backup(100.0, None, debounce_seconds=60.0)
    assert not should_run_debounced_backup(130.0, 100.0, debounce_seconds=60.0)
    assert should_run_debounced_backup(161.0, 100.0, debounce_seconds=60.0)


def test_worker_dispatch_scrubs_sandbox_env() -> None:
    root = Path(__file__).resolve().parents[1]
    source = (
        root / "auction_etl" / "services" / "local_refresh_dispatch.py"
    ).read_text(encoding="utf-8")
    assert "scrub_worker_environment" in source


def test_refresh_complete_and_shelf_add_trigger_backup() -> None:
    root = Path(__file__).resolve().parents[1]
    refresh = (
        root / "auction_etl" / "services" / "refresh_jobs.py"
    ).read_text(encoding="utf-8")
    shelf = (
        root / "auction_etl" / "services" / "collection_shelf.py"
    ).read_text(encoding="utf-8")
    assert "run_warehouse_backup_best_effort" in refresh
    assert "run_warehouse_backup_best_effort" in shelf


def test_backup_script_captures_indexes_and_prunes() -> None:
    root = Path(__file__).resolve().parents[1]
    script = (root / "scripts" / "backup-auction-warehouse.sh").read_text(
        encoding="utf-8"
    )
    assert "indexes.tsv" in script
    assert "pg_indexes" in script
    assert "prune_old_backups" in script


def test_scrub_worker_environment_strips_cursor_sandbox() -> None:
    env = {
        "HOME": "/Users/tom",
        "PATH": "/usr/bin",
        "CURSOR_SANDBOX": "seatbelt",
        "__CURSOR_SANDBOX_OWNED_ENV": "TMPDIR",
        "TMPDIR": "/var/folders/xx/cursor-sandbox-cache/T",
        "PIP_CACHE_DIR": "/var/folders/xx/cursor-sandbox-cache/pip",
        "PLAYWRIGHT_BROWSERS_PATH": "/var/folders/xx/cursor-sandbox-cache/playwright",
        "DATABASE_URL": "postgresql+psycopg://auction:auction@127.0.0.1:5544/auction_warehouse",
        "AUCTION_ENV": "development",
    }
    cleaned = scrub_worker_environment(env)
    assert "CURSOR_SANDBOX" not in cleaned
    assert "__CURSOR_SANDBOX_OWNED_ENV" not in cleaned
    assert "PIP_CACHE_DIR" not in cleaned
    assert "PLAYWRIGHT_BROWSERS_PATH" not in cleaned
    assert cleaned["HOME"] == "/Users/tom"
    assert cleaned["DATABASE_URL"].endswith("auction_warehouse")
    assert cleaned["AUCTION_ENV"] == "development"
    # Seatbelt-owned TMPDIR must not leak into the worker.
    assert cleaned.get("TMPDIR") != env["TMPDIR"]
