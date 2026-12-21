"""Deployment and cloud architecture documentation contracts."""

from __future__ import annotations

from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]

README = ROOT / "README.md"
ARCHITECTURE = ROOT / "docs" / "ARCHITECTURE.md"
ENGINEERING = ROOT / "docs" / "ENGINEERING.md"
DEPLOYMENT = ROOT / "docs" / "DEPLOYMENT.md"
DATABASE = ROOT / "docs" / "DATABASE_DEPLOYMENT.md"


def read(path: Path) -> str:
    """Read UTF-8 repository documentation."""
    return path.read_text(encoding="utf-8")


def test_readme_contains_collector_ledger_architecture() -> None:
    """README exposes Auction ETL and the local architecture."""
    value = read(README)

    assert "# Auction ETL" in value
    assert "one collector" in value
    assert "Buyee" in value
    assert "## What problem we aim to solve" in value
    assert "## Why this v2 overhaul, before v3" in value
    assert "## Architecture overview" in value
    assert "## Breakdown" in value
    assert "```mermaid" in value
    assert "Vercel" in value
    assert "Neon" in value
    assert "5544" in value
    assert "Railway" in value


def test_local_docs_expose_c4_and_partial_dockerization() -> None:
    """Local docs keep C4 L1-L3 and the mixed Docker/host runtime."""
    readme = read(README)
    architecture = read(ARCHITECTURE)

    assert "### C4 Level 1 — System context" in readme
    assert "### C4 Level 2 — Containers" in readme
    assert "### C4 Level 3 — Collector Review components" in readme
    assert "### C4 Level 3 — Refresh components" in readme
    assert "partially Dockerized" in readme
    assert "#### C4 Level 1 — Context" in architecture
    assert "#### C4 Level 2 — Containers" in architecture
    assert "#### C4 Level 3 — Collector Review components" in architecture
    assert "#### C4 Level 3 — Refresh components" in architecture
    assert "partially Dockerized" in architecture
    assert "Host processes" in architecture or "host processes" in architecture

    engineering = read(ENGINEERING)
    assert "## Why we chose this shape" in engineering
    assert "## Why this stack" in engineering
    assert "## Why this v2 overhaul, before v3" in engineering
    assert "## Breakthroughs" in engineering
    assert "What v3 can take" in engineering
    assert "## Usual collector workflow" in engineering
    assert "## Usual operator workflow on this Mac" in engineering
    assert "partially Dockerized" in engineering
    assert "https://localhost:8501" in engineering
    assert "Keep data fresh" in engineering
    assert "loadtest@example.invalid" in engineering
    assert "HTTP/1.1" in readme
    assert "HTTP/1.1" in architecture
    assert "HTTP/1.1" in engineering
    assert "NodePort" in engineering
    assert "--http1.1" in engineering


def test_architecture_separates_control_plane_and_worker() -> None:
    """Long-running browser work remains outside web execution."""
    value = read(ARCHITECTURE)

    assert "Vercel control plane" in value
    assert "Logical refresh execution role" in value
    assert "Neon PostgreSQL" in value
    assert "spawn detached ingestion processes" in value
    assert "treat local files as shared refresh state" in value


def test_architecture_preserves_incremental_marketplace_contracts() -> None:
    """Documentation preserves the three incremental policies."""
    value = read(ARCHITECTURE)

    assert "calculate new warehouse IDs" in value
    assert "bounded known-overlap threshold" in value
    assert "enrich only new identities" in value


def test_deployment_preserves_buyee_browser_contract() -> None:
    """Cloud deployment retains validated Buyee compatibility."""
    value = read(DEPLOYMENT)

    assert "headed Chromium" in value
    assert "offscreen placement" in value
    assert "persistent browser context" in value
    assert "Do not silently re-enable true headless mode." in value


def test_database_plan_separates_runtime_and_migrations() -> None:
    """Runtime and migration connection purposes are documented."""
    value = read(DATABASE)

    assert "DATABASE_URL=<managed PostgreSQL application connection>" in value
    assert (
        "DATABASE_URL_MIGRATIONS=<direct non-pooled PostgreSQL connection>"
        in value
    )
    assert "Alembic migrations use the direct migration URL." in value


def test_database_plan_contains_durable_refresh_schema() -> None:
    """Cloud refresh state is database-backed."""
    value = read(DATABASE)

    assert "ops.refresh_job" in value
    assert "ops.refresh_marketplace" in value
    assert "ops.refresh_event" in value
    assert "FOR UPDATE SKIP LOCKED" in value
    assert "lease_expires_at" in value


def test_docs_keep_production_cutover_explicit() -> None:
    """Source promotion does not silently claim production cutover."""
    readme = read(README)
    deployment = read(DEPLOYMENT)

    assert "production runtime/data cutover" in readme
    assert "does not represent production runtime/data cutover" in readme
    assert "Cloud production cutover is not yet approved." in deployment
    assert (
        "Cloud cutover is not complete until these are implemented and accepted:"
        not in readme
    )
