"""Dual-run FastAPI health and SPA smoke tests (no warehouse writes)."""

from __future__ import annotations

from fastapi.testclient import TestClient

from auction_etl.web_api.app import create_app


def test_api_health_ok() -> None:
    client = TestClient(create_app())
    response = client.get("/api/health")
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["service"] == "auction-etl-web-api"


def test_auth_me_requires_session() -> None:
    client = TestClient(create_app())
    response = client.get("/api/auth/me")
    assert response.status_code == 401


def test_spa_index_served() -> None:
    client = TestClient(create_app())
    response = client.get("/")
    assert response.status_code == 200
    assert "text/html" in response.headers.get("content-type", "")


def test_nav_endpoint() -> None:
    client = TestClient(create_app())
    response = client.get("/api/nav")
    assert response.status_code == 200
    sections = response.json()["sections"]
    titles = [section["title"] for section in sections]
    assert titles == [
        "Start here",
        "Analysis & reports",
        "Pressing library",
        "Advanced tools",
    ]
    start = sections[0]
    assert start.get("description")
    labels = [item["label"] for item in start["items"]]
    assert "Review marketplace sales" in labels
    assert "Check listing completeness" in labels


def test_library_routes_require_auth() -> None:
    client = TestClient(create_app())
    for path in (
        "/api/library/pressings",
        "/api/library/readiness",
        "/api/library/scoring-rules",
        "/api/library/media-types",
    ):
        response = client.get(path)
        assert response.status_code == 401, path
