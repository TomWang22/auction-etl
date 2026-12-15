"""FastAPI application factory for the React dual-run UI."""

from __future__ import annotations

from pathlib import Path

import httpx
from fastapi import FastAPI, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

from auction_etl.web_api.config import get_settings
from auction_etl.web_api.nav import NAVIGATION_SECTIONS
from auction_etl.web_api.routes import (
    analytics,
    artists,
    auth,
    collection,
    health,
    library,
    match,
    pages,
    refresh,
    review,
)


def create_app() -> FastAPI:
    """Build the ASGI app that terminates TLS on 8501 via uvicorn."""
    settings = get_settings()
    app = FastAPI(title="Auction ETL", version="0.1.0")
    app.add_middleware(
        SessionMiddleware,
        secret_key=settings.session_secret,
        session_cookie=settings.cookie_name,
        https_only=settings.cookie_secure,
        same_site="lax",
        max_age=60 * 60 * 24 * 14,
    )

    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(review.router)
    app.include_router(collection.router)
    app.include_router(analytics.router)
    app.include_router(artists.router)
    app.include_router(refresh.router)
    app.include_router(match.router)
    app.include_router(library.router)
    app.include_router(pages.router)

    @app.get("/api/nav")
    def api_nav() -> dict[str, object]:
        return {"sections": list(NAVIGATION_SECTIONS)}

    dist = settings.web_dist
    assets_dir = dist / "assets"
    if assets_dir.is_dir():
        app.mount("/assets", StaticFiles(directory=assets_dir), name="assets")

    @app.api_route(
        "/_stcore/{path:path}",
        methods=["GET", "POST", "PUT", "DELETE", "PATCH", "OPTIONS", "HEAD"],
    )
    @app.api_route(
        "/_stcore/{path:path}/",
        methods=["GET", "POST", "PUT", "DELETE", "PATCH", "OPTIONS", "HEAD"],
    )
    async def proxy_streamlit_core(path: str, request: Request) -> Response:
        return await _proxy_streamlit(request, f"/_stcore/{path}")

    async def _proxy_streamlit(request: Request, path: str) -> Response:
        upstream = settings.streamlit_upstream
        if not upstream:
            return JSONResponse(
                {"detail": "Streamlit upstream is not configured."},
                status_code=404,
            )
        url = f"{upstream.rstrip('/')}{path}"
        if request.url.query:
            url = f"{url}?{request.url.query}"
        headers = {
            key: value
            for key, value in request.headers.items()
            if key.lower() not in {"host", "content-length"}
        }
        body = await request.body()
        async with httpx.AsyncClient(timeout=60.0, follow_redirects=False) as client:
            upstream_response = await client.request(
                request.method,
                url,
                headers=headers,
                content=body,
            )
        excluded = {"content-encoding", "transfer-encoding", "content-length"}
        response_headers = {
            key: value
            for key, value in upstream_response.headers.items()
            if key.lower() not in excluded
        }
        return Response(
            content=upstream_response.content,
            status_code=upstream_response.status_code,
            headers=response_headers,
            media_type=upstream_response.headers.get("content-type"),
        )

    @app.get("/{full_path:path}")
    async def spa_or_proxy(full_path: str, request: Request) -> Response:
        # Never shadow API routes (mounted above). This is a catch-all for GET.
        if full_path.startswith("api/"):
            return JSONResponse({"detail": "Not found."}, status_code=404)

        # Dual-run: Streamlit multipage paths still served from 8502 when enabled.
        streamlit_prefixes = (
            "Home",
            "My_Collection",
            "Ingest_New_Auctions",
            "Artists_to_Track",
            "New_Auction_Intake",
            "Listing_Completeness",
            "Pressing_",
            "Normalization_",
            "Completeness_",
            "Latest_Auction",
            "Evidence",
            "Cohort_",
            "Deterministic_",
            "Media_Profile",
            "Reference_Record",
            "static",
            "component",
        )
        if settings.streamlit_upstream and any(
            full_path == prefix or full_path.startswith(prefix)
            for prefix in streamlit_prefixes
        ):
            return await _proxy_streamlit(request, f"/{full_path}")

        index = dist / "index.html"
        candidate = (dist / full_path).resolve()
        dist_resolved = dist.resolve()
        if (
            full_path
            and candidate.is_file()
            and (
                candidate == dist_resolved
                or dist_resolved in candidate.parents
            )
        ):
            return FileResponse(candidate)
        if index.is_file():
            # Avoid sticky dark-theme / stale SPA bundles after rebuilds.
            return FileResponse(
                index,
                headers={
                    "Cache-Control": "no-store, no-cache, must-revalidate",
                    "Pragma": "no-cache",
                },
            )
        return JSONResponse(
            {
                "detail": "React build missing. Run: cd web && npm install && npm run build",
                "path": full_path,
            },
            status_code=503,
        )

    return app


app = create_app()
