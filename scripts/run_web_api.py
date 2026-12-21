#!/usr/bin/env python3
"""Run the React FastAPI app. Caddy terminates TLS/HTTP2 on port 8501."""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
ASGI_APPLICATION = "auction_etl.web_api.asgi:app"


def _worker_count(raw: str) -> int:
    try:
        value = int(raw)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("workers must be an integer") from exc
    if value < 1:
        raise argparse.ArgumentTypeError("workers must be >= 1")
    return value


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8503)
    parser.add_argument(
        "--workers",
        type=_worker_count,
        default=int(os.environ.get("AUCTION_API_WORKERS", "1")),
        help="Hypercorn worker processes. Default 1. Values >1 use hypercorn.run.",
    )
    parser.add_argument(
        "--reload",
        action="store_true",
        help="Dev auto-reload (disables multi-worker).",
    )
    parser.add_argument(
        "--http",
        action="store_true",
        help="Serve plain HTTP/2 cleartext. Caddy terminates TLS on 8501.",
    )
    parser.add_argument(
        "--tls",
        action="store_true",
        help="Terminate mkcert TLS in the ASGI server. Use only without Caddy.",
    )
    args = parser.parse_args()

    os.chdir(REPO_ROOT)
    sys.path.insert(0, str(REPO_ROOT))
    os.environ["PYTHONPATH"] = (
        str(REPO_ROOT)
        if not os.environ.get("PYTHONPATH")
        else f"{REPO_ROOT}{os.pathsep}{os.environ['PYTHONPATH']}"
    )

    # Drop inherited IDE/agent proxies so Yahoo OIDC token exchange is direct.
    for key in (
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "ALL_PROXY",
        "http_proxy",
        "https_proxy",
        "all_proxy",
        "SOCKS_PROXY",
        "SOCKS5_PROXY",
        "socks_proxy",
        "socks5_proxy",
        "GIT_HTTP_PROXY",
        "GIT_HTTPS_PROXY",
    ):
        os.environ.pop(key, None)

    from auction_etl.web_api.config import get_settings

    settings = get_settings()
    use_tls = bool(args.tls) and not bool(args.http)
    if use_tls and (
        not settings.cert_file.is_file() or not settings.key_file.is_file()
    ):
        print(
            f"TLS certs missing at {settings.cert_file} / {settings.key_file}",
            file=sys.stderr,
        )
        return 1

    from hypercorn.config import Config
    from hypercorn.middleware import ProxyFixMiddleware

    from auction_etl.web_api.app import app as fastapi_app

    asgi_app = ProxyFixMiddleware(fastapi_app, mode="legacy", trusted_hops=1)
    config = Config()
    config.bind = [f"{args.host}:{args.port}"]
    config.alpn_protocols = ["h2", "http/1.1"]
    # Caddy keeps one h2c connection to Hypercorn. Default 1000 requests
    # sends GOAWAY and Caddy turns in-flight streams into 502.
    config.keep_alive_max_requests = 1_000_000
    config.h2_max_concurrent_streams = 256
    config.use_reloader = bool(args.reload)
    workers = 1 if args.reload else args.workers
    config.workers = workers
    if use_tls:
        config.certfile = str(settings.cert_file)
        config.keyfile = str(settings.key_file)

    if workers > 1:
        from hypercorn.run import run as hypercorn_run

        config.application_path = ASGI_APPLICATION
        return hypercorn_run(config)

    from hypercorn.asyncio import serve

    asyncio.run(serve(asgi_app, config))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
