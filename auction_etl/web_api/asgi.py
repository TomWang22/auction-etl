"""ASGI entry for Hypercorn workers behind Caddy."""

from __future__ import annotations

from hypercorn.middleware import ProxyFixMiddleware

from auction_etl.web_api.app import app as fastapi_app

app = ProxyFixMiddleware(fastapi_app, mode="legacy", trusted_hops=1)
