"""Successful marketplace refresh must not fail on a dirty git worktree."""

from __future__ import annotations

from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
ROUND = ROOT / "scripts" / "run_multisource_ingestion_round.py"


def test_tracked_repo_change_during_refresh_is_soft_warning() -> None:
    """Local edits during a long refresh must not flip a green run to Failed."""

    source = ROUND.read_text(encoding="utf-8")
    marker = "changed during source refresh."
    assert marker in source

    start = source.index("WARNING: Tracked repository content")
    end = source.index("evidence = (", start)
    window = source[start:end]

    assert "changed during source refresh." in window
    assert "Marketplace results were kept" in window
    assert "raise MultiSourceIngestionError" not in window
    assert "tracked_hash_unchanged" in source
    assert "tracked_after" in source[start - 400 : start]
