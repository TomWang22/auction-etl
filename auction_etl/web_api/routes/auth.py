"""OIDC login / session endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from starlette.responses import RedirectResponse

from auction_etl.web_api.auth_oidc import (
    account_payload,
    begin_dev_login,
    begin_login,
    complete_callback,
    get_optional_account,
    logout,
)

router = APIRouter(tags=["auth"])


@router.get("/api/auth/me")
def auth_me(request: Request) -> JSONResponse:
    account = get_optional_account(request)
    if account is None:
        return JSONResponse({"detail": "Authentication required."}, status_code=401)
    return JSONResponse(account_payload(account))


@router.get("/api/auth/login")
async def auth_login(request: Request) -> RedirectResponse:
    return await begin_login(request)


@router.get("/api/auth/dev-login")
def auth_dev_login(request: Request) -> RedirectResponse:
    """Development-only local session bootstrap (not available in production)."""
    return begin_dev_login(request)


@router.post("/api/auth/logout")
def auth_logout(request: Request) -> dict[str, str]:
    return logout(request)


@router.get("/oauth2callback")
async def oauth2callback(request: Request) -> RedirectResponse:
    """Yahoo redirect URI — must remain https://localhost:8501/oauth2callback."""
    return await complete_callback(request)
