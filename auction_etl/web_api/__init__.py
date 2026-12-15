"""FastAPI surface for the React SPA (TLS on 8501)."""

from __future__ import annotations

from auction_etl.web_api.app import create_app

__all__ = ["create_app"]
