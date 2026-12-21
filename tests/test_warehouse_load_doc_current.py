"""Load-test notes must match the live Hypercorn keep-alive and isolated copy."""

from __future__ import annotations

from pathlib import Path

DOC = Path(__file__).resolve().parents[1] / "docs" / "warehouse-load-percentiles.md"


def test_warehouse_load_doc_live_keepalive_is_current() -> None:
    text = DOC.read_text(encoding="utf-8")

    assert "still needs a restart" not in text
    assert "keep_alive_max_requests" in text
    assert "1,200 HTTP/2 health GETs" in text or "1200 HTTP/2 health GETs" in text
    assert "stream ids 1..2399" in text or "stream ids 1-2399" in text
