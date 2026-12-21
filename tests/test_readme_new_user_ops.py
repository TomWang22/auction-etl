"""New-user README must cover headed Chrome and local working operations."""

from __future__ import annotations

from pathlib import Path

README = Path(__file__).resolve().parents[1] / "README.md"


def test_readme_has_new_user_working_operations() -> None:
    text = README.read_text(encoding="utf-8")

    assert "## What problem we aim to solve" in text
    assert "## Why this v2 overhaul, before v3" in text
    assert "## Architecture overview" in text
    assert "## Breakdown" in text
    assert "## New user: working operations" in text
    assert "brew install caddy mkcert colima uv" in text
    assert "uv sync" in text
    assert "playwright install chrome" in text
    assert "Google Chrome" in text
    assert "profiles/chrome-cdp-facerecords" in text
    assert "profiles/buyee" in text
    assert "AUCTION_CHROME_VISIBLE=1" in text
    assert "scripts/ensure_ebay_owner.py" in text
    assert "scripts/ensure_buyee_owner.py" in text
    assert "password" in text.lower()
    assert "passkey" in text.lower()
    assert ".streamlit/secrets.toml" in text
    assert "./scripts/start-local.sh" in text
    assert "curl --http2" in text or "curl -sk --http2" in text
    assert "Isolated `:8511` stays down" in text
    assert "8512" in text
    assert "loadtest@example.invalid" in text


def test_readme_hand_start_uses_caddy_hypercorn_not_streamlit_on_8501() -> None:
    text = README.read_text(encoding="utf-8")

    assert "python -m streamlit run" not in text
    assert "scripts/run_web_api.py" in text
    assert "scripts/run_caddy.sh" in text
    assert "h2c" in text
    assert "Hypercorn" in text
