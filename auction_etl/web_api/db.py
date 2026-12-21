"""Shared SQLAlchemy engine for the web API."""

from __future__ import annotations

from functools import lru_cache

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine

from auction_etl.web_api.config import get_settings


@lru_cache(maxsize=1)
def get_engine() -> Engine:
    """Return the process-local warehouse engine."""
    return create_engine(
        get_settings().database_url,
        pool_pre_ping=True,
        connect_args={"prepare_threshold": None},
    )
