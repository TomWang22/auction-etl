"""Hypercorn workers are the modest Collector Review scale lever."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_run_web_api_keeps_one_worker_on_asyncio_serve() -> None:
    source = (ROOT / "scripts" / "run_web_api.py").read_text(encoding="utf-8")

    assert '"--workers"' in source
    assert "AUCTION_API_WORKERS" in source
    assert "asyncio.run(serve(asgi_app, config))" in source
    assert "hypercorn.run" in source
    assert "config.workers" in source
    assert "auction_etl.web_api.asgi:app" in source


def test_asgi_module_wraps_proxyfix_for_spawned_workers() -> None:
    source = (ROOT / "auction_etl" / "web_api" / "asgi.py").read_text(
        encoding="utf-8"
    )

    assert "ProxyFixMiddleware" in source
    assert "trusted_hops=1" in source
    assert "from auction_etl.web_api.app import app as fastapi_app" in source


def test_run_web_api_accepts_integer_workers_flag() -> None:
    import subprocess
    import sys

    completed = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts" / "run_web_api.py"),
            "--help",
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    assert "--workers WORKERS" in completed.stdout


def test_readme_documents_workers_without_requiring_redis() -> None:
    readme = (ROOT / "README.md").read_text(encoding="utf-8")

    assert "AUCTION_API_WORKERS" in readme
    assert "Redis" in readme
    assert "Lua" in readme
    assert "Do not add Redis" in readme
