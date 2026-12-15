"""Runtime settings for the React FastAPI app."""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DATABASE_URL = (
    "postgresql+psycopg://auction:auction@127.0.0.1:5544/auction_warehouse"
)


def sqlalchemy_database_url(url: str) -> str:
    """Normalize DATABASE_URL for SQLAlchemy + psycopg."""
    value = url.strip()
    if value.startswith("postgres://"):
        return "postgresql+psycopg://" + value[len("postgres://") :]
    if value.startswith("postgresql://") and "+psycopg" not in value:
        return "postgresql+psycopg://" + value[len("postgresql://") :]
    return value


@dataclass(frozen=True, slots=True)
class WebApiSettings:
    """Process settings for local dual-run / React serving."""

    database_url: str
    session_secret: str
    oidc_client_id: str
    oidc_client_secret: str
    oidc_redirect_uri: str
    oidc_metadata_url: str
    oidc_scope: str
    oidc_prompt: str
    cert_file: Path
    key_file: Path
    web_dist: Path
    streamlit_upstream: str | None
    cookie_secure: bool
    cookie_name: str


def _load_streamlit_auth() -> dict[str, object]:
    path = REPO_ROOT / ".streamlit" / "secrets.toml"
    if not path.is_file():
        return {}
    with path.open("rb") as handle:
        raw = tomllib.load(handle)
    auth = raw.get("auth")
    return dict(auth) if isinstance(auth, dict) else {}


@lru_cache(maxsize=1)
def get_settings() -> WebApiSettings:
    """Load settings from env + Streamlit secrets (OIDC credentials)."""
    auth = _load_streamlit_auth()
    client_kwargs = auth.get("client_kwargs")
    kwargs = dict(client_kwargs) if isinstance(client_kwargs, dict) else {}

    redirect = (
        os.environ.get("OIDC_REDIRECT_URI", "").strip()
        or str(auth.get("redirect_uri") or "").strip()
        or "https://localhost:8501/oauth2callback"
    )
    secret = (
        os.environ.get("AUCTION_SESSION_SECRET", "").strip()
        or str(auth.get("cookie_secret") or "").strip()
        or "dev-only-change-me"
    )
    upstream = os.environ.get("AUCTION_STREAMLIT_UPSTREAM", "").strip() or None

    return WebApiSettings(
        database_url=sqlalchemy_database_url(
            os.environ.get("DATABASE_URL", DEFAULT_DATABASE_URL)
        ),
        session_secret=secret,
        oidc_client_id=str(
            os.environ.get("OIDC_CLIENT_ID") or auth.get("client_id") or ""
        ).strip(),
        oidc_client_secret=str(
            os.environ.get("OIDC_CLIENT_SECRET") or auth.get("client_secret") or ""
        ).strip(),
        oidc_redirect_uri=redirect,
        oidc_metadata_url=str(
            auth.get("server_metadata_url")
            or "https://api.login.yahoo.com/.well-known/openid-configuration"
        ).strip(),
        oidc_scope=str(kwargs.get("scope") or "openid email profile").strip(),
        oidc_prompt=str(kwargs.get("prompt") or "consent").strip(),
        cert_file=REPO_ROOT / ".streamlit" / "certs" / "localhost.pem",
        key_file=REPO_ROOT / ".streamlit" / "certs" / "localhost-key.pem",
        web_dist=REPO_ROOT / "web" / "dist",
        streamlit_upstream=upstream,
        cookie_secure=redirect.startswith("https://"),
        cookie_name="auction_etl_session",
    )
