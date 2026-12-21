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
    assert "live-h3-cold-keyed-lo0.pcap" in text
    assert "c1d719e408ab60d692347c6d791e34ece99d6da3eb6ea923d58d94f2d04517b5" in text
    assert "ALPN `h3`" in text
    assert "0-RTT is not required to prove QUIC" in text
    assert "quic.long.packet_type` `0,1`" in text or "Initial + 0-RTT" in text
    assert "full-h2-h3-walk-lo0.pcap" in text
    assert "58 GETs" in text
    assert "live-h1h2h3-health-lo0.pcap" in text
    assert "1be1f6744f9de39a2b10c4e3b0f21c32d2f2335f9865b0934abd4691df06e01c" in text
    assert "full-h1h2h3-walk-lo0.pcap" in text
    assert "d443387ec4de2ff2393e4df86eb9482fa5fde1899783a02757a5f4096ccfb41c" in text
    assert "87 GETs" in text
    assert "HTTP/1.1 29/29" in text
    assert "ALPN `http/1.1`" in text
