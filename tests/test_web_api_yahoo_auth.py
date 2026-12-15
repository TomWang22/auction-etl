"""Yahoo OIDC principal reuse and callback session for the React web API."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from auction_etl.web_api.app import create_app
from auction_etl.web_api.auth_oidc import YAHOO_ISSUER, _principal_from_yahoo_userinfo
from auction_etl.web_api.config import get_settings


@pytest.fixture()
def client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv("AUCTION_ENV", "development")
    monkeypatch.setenv("OIDC_ENV", "development")
    # http redirect keeps SessionMiddleware cookies non-Secure so TestClient
    # (http://testserver) round-trips oidc_state across the Yahoo callback.
    monkeypatch.setenv(
        "OIDC_REDIRECT_URI",
        "http://localhost:8501/oauth2callback",
    )
    monkeypatch.setenv("AUCTION_ALLOW_DEV_LOGIN", "1")
    get_settings.cache_clear()
    app = create_app()
    with TestClient(app) as test_client:
        yield test_client
    get_settings.cache_clear()


def test_principal_reuses_streamlit_yahoo_issuer_by_subject() -> None:
    principal = _principal_from_yahoo_userinfo(
        {
            "sub": "WSAJCXY227PBJIX7AM3AMNB2LA",
            "email": "tomwang22@yahoo.com",
            "name": "Tom Wang",
        }
    )
    assert principal.provider == YAHOO_ISSUER
    assert principal.subject == "WSAJCXY227PBJIX7AM3AMNB2LA"


def test_principal_reuses_existing_row_when_provider_would_collide() -> None:
    """Without reuse, provider='yahoo' + same email hits app_user_email_lower_idx."""
    from auction_etl.services.account_access import resolve_or_create_personal_account
    from auction_etl.web_api.db import get_engine

    principal = _principal_from_yahoo_userinfo(
        {
            "sub": "WSAJCXY227PBJIX7AM3AMNB2LA",
            "email": "tomwang22@yahoo.com",
            "name": "Tom Wang",
            # userinfo often omits iss; naive code would invent a new provider.
        }
    )
    assert principal.provider == YAHOO_ISSUER
    context = resolve_or_create_personal_account(get_engine(), principal)
    assert context.email == "tomwang22@yahoo.com"

    with get_engine().connect() as connection:
        count = connection.execute(
            text(
                """
                SELECT count(*)
                FROM identity.app_user
                WHERE lower(email) = lower(:email)
                """
            ),
            {"email": "tomwang22@yahoo.com"},
        ).scalar_one()
    assert count == 1


def test_yahoo_httpx_client_ignores_proxy_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """OIDC must not route through a broken local HTTP_PROXY (ConnectError)."""
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:9")
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:9")
    import inspect

    from auction_etl.web_api import auth_oidc

    source = inspect.getsource(auth_oidc._complete_callback)
    assert "trust_env=False" in source


def test_oauth2callback_establishes_session(client: TestClient) -> None:
    begin = client.get("/api/auth/login", follow_redirects=False)
    assert begin.status_code == 302
    location = begin.headers["location"]
    assert "api.login.yahoo.com" in location
    state = parse_qs(urlparse(location).query)["state"][0]

    token_json = {"access_token": "test-access-token"}
    userinfo_json = {
        "sub": "WSAJCXY227PBJIX7AM3AMNB2LA",
        "email": "tomwang22@yahoo.com",
        "name": "Tom Wang",
    }

    mock_client = MagicMock()
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=None)
    token_response = MagicMock()
    token_response.status_code = 200
    token_response.json.return_value = token_json
    userinfo_response = MagicMock()
    userinfo_response.status_code = 200
    userinfo_response.json.return_value = userinfo_json
    mock_client.post = AsyncMock(return_value=token_response)
    mock_client.get = AsyncMock(return_value=userinfo_response)

    with patch("auction_etl.web_api.auth_oidc.httpx.AsyncClient", return_value=mock_client):
        with patch(
            "auction_etl.web_api.auth_oidc.attach_development_warehouse_visibility"
        ) as attach:
            callback = client.get(
                f"/oauth2callback?code=test-code&state={state}",
                follow_redirects=False,
            )

    assert callback.status_code == 302
    assert callback.headers["location"] == "/"
    attach.assert_called_once()

    me = client.get("/api/auth/me")
    assert me.status_code == 200
    body = me.json()
    assert body["email"] == "tomwang22@yahoo.com"
