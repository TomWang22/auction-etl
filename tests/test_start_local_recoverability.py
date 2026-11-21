"""Source contracts for start-local Colima recreate + restore-from-latest."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
START_LOCAL = ROOT / "scripts" / "start-local.sh"


def test_start_local_recreates_and_restores_from_latest_dump() -> None:
    source = START_LOCAL.read_text(encoding="utf-8")
    assert "colima start" in source
    assert "compose" in source
    assert "up -d db" in source or 'up -d" db' in source or "up -d db" in source
    assert "pg_restore" in source
    assert "alembic upgrade head" in source
    assert "enforce-local-warehouse-tuning" in source
    assert "latest_dump" in source or "latest_dump_path" in source
    assert "Nothing was created" not in source or "compose" in source
    # Must refuse empty warehouse without a dump.
    assert "No warehouse backup" in source or "no dump" in source.lower() or "latest dump" in source.lower()
