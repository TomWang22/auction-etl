#!/usr/bin/env python3
"""Run the React FastAPI app with local mkcert TLS on port 8501."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8501)
    parser.add_argument(
        "--reload",
        action="store_true",
        help="Dev auto-reload (disables multi-worker).",
    )
    args = parser.parse_args()

    os.chdir(REPO_ROOT)
    sys.path.insert(0, str(REPO_ROOT))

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
    if not settings.cert_file.is_file() or not settings.key_file.is_file():
        print(
            f"TLS certs missing at {settings.cert_file} / {settings.key_file}",
            file=sys.stderr,
        )
        return 1

    import uvicorn

    uvicorn.run(
        "auction_etl.web_api.app:app",
        host=args.host,
        port=args.port,
        reload=args.reload,
        ssl_certfile=str(settings.cert_file),
        ssl_keyfile=str(settings.key_file),
        proxy_headers=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
