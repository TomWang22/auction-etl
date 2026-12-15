"""Health endpoints (no warehouse mutation)."""

from __future__ import annotations

from fastapi import APIRouter

router = APIRouter(tags=["health"])


@router.get("/api/health")
def api_health() -> dict[str, str]:
    """Liveness for dual-run cutover checks."""
    return {"status": "ok", "service": "auction-etl-web-api"}
