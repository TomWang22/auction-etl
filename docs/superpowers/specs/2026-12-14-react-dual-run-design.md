# Streamlit → React dual-run (port 8501, DB-safe)

## Goal

Replace the Streamlit UI with a Vite React SPA + FastAPI JSON API while keeping `https://localhost:8501` and the Yahoo OIDC callback. Warehouse schema stays unchanged; APIs wrap existing `auction_etl` services only.

## Architecture

- **8501:** TLS terminator (mkcert certs in `.streamlit/certs/`) serving FastAPI: `/api/*`, static SPA, and (during dual-run) reverse-proxy to Streamlit for any leftover paths.
- **8502:** Streamlit HTTP-only on loopback while dual-run is enabled; retired once all nav routes are React.
- **DB:** No Alembic; writes only through existing service paths.

## Auth

FastAPI owns OIDC session cookies compatible with `https://localhost:8501/oauth2callback`, reusing `resolve_or_create_personal_account` and visibility helpers.

## Migration order

1. Backup runbook + scaffold + `/api/health`
2. Auth + nav shell
3. Review
4. My collection
5. Remaining nav pages
6. Retire Streamlit from local start

## Non-goals

Schema redesign, ingest/Vercel refresh contract changes, publication-pack export.
