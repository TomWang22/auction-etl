"""Docker Collector Review stays off the live :8501 door."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_docker_caddyfile_uses_http2_on_isolated_port() -> None:
    source = (ROOT / "Caddyfile.collector-docker").read_text(encoding="utf-8")

    assert "protocols h1 h2" in source
    assert "h3" not in source
    assert "https://:8521" in source
    assert "reverse_proxy h2c://collector-api:8503" in source
    assert "8501" not in source


def test_compose_publishes_isolated_https_port() -> None:
    source = (ROOT / "compose.collector-review.yml").read_text(encoding="utf-8")

    assert "127.0.0.1:8521:8521" in source
    assert "/udp" not in source
    assert "8501:8501" not in source
    assert "Dockerfile.collector-api" in source
    assert "Dockerfile.collector-caddy" in source
    assert "host.docker.internal:5544" in source


def test_collector_caddy_image_pins_2_8_4() -> None:
    source = (ROOT / "Dockerfile.collector-caddy").read_text(encoding="utf-8")

    assert "FROM caddy:2.8.4" in source
    assert "Caddyfile.collector-docker" in source


def test_collector_api_image_runs_plain_http() -> None:
    source = (ROOT / "Dockerfile.collector-api").read_text(encoding="utf-8")

    assert "scripts/run_web_api.py" in source
    assert '"--http"' in source
    assert "8503" in source
    assert "streamlit" not in source
    run_web_api = (ROOT / "scripts" / "run_web_api.py").read_text(encoding="utf-8")
    assert "hypercorn" in run_web_api
