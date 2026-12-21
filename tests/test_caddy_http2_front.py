"""Collector Review TLS/HTTP2 is terminated by Caddy, then h2c to Hypercorn."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_caddyfile_terminates_http2_on_8501() -> None:
    source = (ROOT / "Caddyfile").read_text(encoding="utf-8")

    assert "protocols h1 h2 h3" in source
    assert "https://localhost:8501" in source
    assert "reverse_proxy h2c://127.0.0.1:8503" in source
    assert "bind 127.0.0.1" in source
    assert "NodePort" not in source
    assert "30443" not in source


def test_web_api_defaults_to_plain_http_behind_caddy() -> None:
    source = (ROOT / "scripts" / "run_web_api.py").read_text(encoding="utf-8")

    assert '"--http"' in source
    assert "default=8503" in source
    assert "hypercorn" in source
    assert "ProxyFixMiddleware" in source
    assert "uvicorn.run" not in source
    assert "keep_alive_max_requests" in source
    assert "h2_max_concurrent_streams" in source


def test_launchagent_starts_caddy_front() -> None:
    source = (ROOT / "scripts" / "com.auction-etl.web-api.plist").read_text(
        encoding="utf-8"
    )

    assert "scripts/run_collector_front.sh" in source
    assert "scripts/run_web_api.py" not in source
