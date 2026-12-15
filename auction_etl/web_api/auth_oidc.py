"""Yahoo OIDC session for FastAPI (callback stays on :8501)."""

from __future__ import annotations

import logging
import os
import secrets
from typing import Any
from urllib.parse import quote
from uuid import UUID

import httpx
from fastapi import Depends, HTTPException, Request
from sqlalchemy import text
from starlette.responses import RedirectResponse

from auction_etl.auth.context import AccountContext, AuthenticatedPrincipal
from auction_etl.auth.oidc_production import (
    YAHOO_AUTHORIZATION_ENDPOINT,
    YAHOO_TOKEN_ENDPOINT,
    classify_oidc_runtime,
)
from auction_etl.services.account_access import resolve_or_create_personal_account
from auction_etl.services.account_visibility import (
    attach_development_warehouse_visibility,
)
from auction_etl.web_api.config import get_settings
from auction_etl.web_api.db import get_engine

logger = logging.getLogger(__name__)

SESSION_ACCOUNT_KEY = "account"
YAHOO_USERINFO_ENDPOINT = "https://api.login.yahoo.com/openid/v1/userinfo"
# Must match Streamlit's OIDC `iss` claim so existing warehouse identities reuse.
YAHOO_ISSUER = "https://api.login.yahoo.com"


def _account_from_session(raw: dict[str, Any]) -> AccountContext:
    return AccountContext(
        user_id=UUID(str(raw["user_id"])),
        account_id=UUID(str(raw["account_id"])),
        role=str(raw["role"]),
        email=str(raw["email"]),
        display_name=str(raw["display_name"]),
        is_system_admin=bool(raw.get("is_system_admin")),
    )


def _account_to_session(context: AccountContext) -> dict[str, Any]:
    return {
        "user_id": str(context.user_id),
        "account_id": str(context.account_id),
        "role": context.role,
        "email": context.email,
        "display_name": context.display_name,
        "is_system_admin": context.is_system_admin,
    }


def get_optional_account(request: Request) -> AccountContext | None:
    """Return the signed-in account from the session cookie, if any."""
    raw = request.session.get(SESSION_ACCOUNT_KEY)
    if not isinstance(raw, dict):
        return None
    try:
        return _account_from_session(raw)
    except (KeyError, ValueError, TypeError):
        return None


def require_account(request: Request) -> AccountContext:
    """Require an authenticated account session."""
    account = get_optional_account(request)
    if account is None:
        raise HTTPException(status_code=401, detail="Authentication required.")
    return account


async def begin_login(request: Request) -> RedirectResponse:
    """Start the Yahoo authorization-code flow."""
    settings = get_settings()
    if not settings.oidc_client_id or not settings.oidc_client_secret:
        raise HTTPException(
            status_code=500,
            detail="OIDC client_id/client_secret are not configured.",
        )

    state = secrets.token_urlsafe(24)
    nonce = secrets.token_urlsafe(24)
    request.session["oidc_state"] = state
    request.session["oidc_nonce"] = nonce

    params = {
        "client_id": settings.oidc_client_id,
        "redirect_uri": settings.oidc_redirect_uri,
        "response_type": "code",
        "scope": settings.oidc_scope,
        "prompt": settings.oidc_prompt,
        "state": state,
        "nonce": nonce,
    }
    query = httpx.QueryParams(params)
    return RedirectResponse(
        f"{YAHOO_AUTHORIZATION_ENDPOINT}?{query}",
        status_code=302,
    )


def _principal_from_yahoo_userinfo(userinfo: dict[str, Any]) -> AuthenticatedPrincipal:
    """Build a principal that reuses any existing Streamlit Yahoo identity row."""
    subject = str(userinfo.get("sub") or "").strip()
    email = str(userinfo.get("email") or "").strip()
    display_name = str(
        userinfo.get("name")
        or userinfo.get("nickname")
        or email
        or "Collector"
    ).strip()
    if not subject:
        raise HTTPException(status_code=400, detail="Yahoo subject missing.")
    if not email:
        raise HTTPException(status_code=400, detail="Yahoo email missing.")

    # Prefer an existing warehouse row (Streamlit stored iss as provider).
    provider = YAHOO_ISSUER
    with get_engine().connect() as connection:
        existing = connection.execute(
            text(
                """
                SELECT provider
                FROM identity.app_user
                WHERE subject = :subject
                   OR lower(btrim(email)) = lower(btrim(:email))
                ORDER BY
                  CASE WHEN subject = :subject THEN 0 ELSE 1 END,
                  CASE WHEN provider = :issuer THEN 0 ELSE 1 END,
                  created_at ASC NULLS LAST
                LIMIT 1
                """
            ),
            {
                "subject": subject,
                "email": email,
                "issuer": YAHOO_ISSUER,
            },
        ).scalar_one_or_none()
    if existing:
        provider = str(existing)

    return AuthenticatedPrincipal(
        provider=provider,
        subject=subject,
        email=email,
        display_name=display_name,
    )


async def complete_callback(request: Request) -> RedirectResponse:
    """Exchange the Yahoo code and establish the app session."""
    try:
        return await _complete_callback(request)
    except HTTPException as exc:
        detail = quote(str(exc.detail), safe="")
        return RedirectResponse(f"/login?error={detail}", status_code=302)
    except Exception as exc:
        logger.exception("oauth2callback failed")
        message = str(exc).split("\n", 1)[0].strip() or "Sign-in failed."
        if len(message) > 180:
            message = message[:177] + "..."
        return RedirectResponse(
            f"/login?error={quote(message, safe='')}",
            status_code=302,
        )


async def _complete_callback(request: Request) -> RedirectResponse:
    """Yahoo code exchange + account bootstrap (same identity as Streamlit)."""
    settings = get_settings()
    params = dict(request.query_params)
    error = params.get("error")
    if error:
        raise HTTPException(status_code=400, detail=f"OIDC error: {error}")

    state = params.get("state")
    code = params.get("code")
    expected = request.session.get("oidc_state")
    if not code or not state or state != expected:
        raise HTTPException(
            status_code=400,
            detail="Sign-in session expired. Click Sign in again.",
        )

    # trust_env=False: local agent/IDE proxy env (HTTP_PROXY=127.0.0.1:…)
    # must not intercept Yahoo token/userinfo or ConnectError breaks sign-in.
    async with httpx.AsyncClient(timeout=30.0, trust_env=False) as client:
        token_response = await client.post(
            YAHOO_TOKEN_ENDPOINT,
            data={
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": settings.oidc_redirect_uri,
                "client_id": settings.oidc_client_id,
                "client_secret": settings.oidc_client_secret,
            },
            headers={"Accept": "application/json"},
        )
        if token_response.status_code >= 400:
            logger.warning(
                "Yahoo token exchange failed status=%s body=%s",
                token_response.status_code,
                token_response.text[:300],
            )
            raise HTTPException(
                status_code=400,
                detail="Yahoo token exchange failed.",
            )
        token = token_response.json()
        access_token = str(token.get("access_token") or "")
        if not access_token:
            raise HTTPException(status_code=400, detail="Yahoo access_token missing.")

        userinfo_response = await client.get(
            YAHOO_USERINFO_ENDPOINT,
            headers={"Authorization": f"Bearer {access_token}"},
        )
        if userinfo_response.status_code >= 400:
            logger.warning(
                "Yahoo userinfo failed status=%s body=%s",
                userinfo_response.status_code,
                userinfo_response.text[:300],
            )
            raise HTTPException(status_code=400, detail="Yahoo userinfo failed.")
        userinfo = userinfo_response.json()

    principal = _principal_from_yahoo_userinfo(userinfo)
    engine = get_engine()
    context = resolve_or_create_personal_account(engine, principal)
    try:
        attach_development_warehouse_visibility(engine, context.account_id)
    except Exception:
        # Sign-in should still succeed; visibility can be repaired later.
        logger.exception(
            "attach_development_warehouse_visibility failed account=%s",
            context.account_id,
        )

    request.session.pop("oidc_state", None)
    request.session.pop("oidc_nonce", None)
    request.session[SESSION_ACCOUNT_KEY] = _account_to_session(context)
    logger.info(
        "oauth2callback ok email=%s account=%s",
        context.email,
        context.account_id,
    )
    return RedirectResponse("/", status_code=302)


def logout(request: Request) -> dict[str, str]:
    """Clear the app session."""
    request.session.clear()
    return {"status": "ok"}


def account_payload(context: AccountContext) -> dict[str, Any]:
    """JSON shape for /api/auth/me."""
    return {
        "user_id": str(context.user_id),
        "account_id": str(context.account_id),
        "role": context.role,
        "email": context.email,
        "display_name": context.display_name,
        "is_system_admin": context.is_system_admin,
    }


def _load_local_dev_account() -> AccountContext:
    """Pick an existing local membership for development smoke login."""
    engine = get_engine()
    with engine.connect() as connection:
        row = connection.execute(
            text(
                """
                SELECT
                    m.user_id::text,
                    m.account_id::text,
                    m.role,
                    u.email,
                    u.display_name,
                    COALESCE(u.is_system_admin, false) AS is_system_admin
                FROM identity.account_member m
                JOIN identity.app_user u ON u.id = m.user_id
                ORDER BY m.created_at NULLS LAST, u.email
                LIMIT 1
                """
            )
        ).mappings().first()
    if row is None:
        raise HTTPException(
            status_code=503,
            detail="No local identity.account_member row for dev login.",
        )
    return AccountContext(
        user_id=UUID(str(row["user_id"])),
        account_id=UUID(str(row["account_id"])),
        role=str(row["role"] or "owner"),
        email=str(row["email"] or ""),
        display_name=str(row["display_name"] or row["email"] or "Collector"),
        is_system_admin=bool(row["is_system_admin"]),
    )


def begin_dev_login(request: Request) -> RedirectResponse:
    """Local-only session bootstrap for development smoke tests.

    Enabled when AUCTION_ENV/OIDC_ENV is development unless
    AUCTION_ALLOW_DEV_LOGIN is explicitly set to 0/false/no.
    """
    if classify_oidc_runtime() != "development":
        raise HTTPException(status_code=404, detail="Not found.")
    flag = os.environ.get("AUCTION_ALLOW_DEV_LOGIN", "1").strip().casefold()
    if flag in {"0", "false", "no", "off"}:
        raise HTTPException(status_code=404, detail="Not found.")

    context = _load_local_dev_account()
    attach_development_warehouse_visibility(
        get_engine(),
        context.account_id,
    )
    request.session[SESSION_ACCOUNT_KEY] = _account_to_session(context)
    return RedirectResponse("/", status_code=302)
