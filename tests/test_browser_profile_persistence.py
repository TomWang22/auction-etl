"""Tests for persistent browser-profile paths."""

from __future__ import annotations

from pathlib import Path

import pytest

from auction_etl.browser.profiles import (
    profile_path,
    profile_root,
)


def test_profile_root_uses_environment(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Use configured persistent storage."""
    expected = tmp_path / "profiles"

    monkeypatch.setenv(
        "AUCTION_BROWSER_PROFILE_ROOT",
        str(expected),
    )

    assert profile_root() == expected
    assert expected.is_dir()


def test_named_profile_uses_configured_root(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Place eBay profiles beneath persistent storage."""
    root = tmp_path / "profiles"

    monkeypatch.setenv(
        "AUCTION_BROWSER_PROFILE_ROOT",
        str(root),
    )

    path = profile_path(
        "facerecords"
    )

    assert path == root / "facerecords"
    assert path.is_dir()


def test_ebay_local_crawl_uses_installed_chrome_matching_storage_state() -> None:
    """Prefer live CDP, with installed Chrome plus healthy state as fallback."""
    source = (
        Path(__file__).resolve().parents[1]
        / "auction_etl"
        / "browser"
        / "manager.py"
    ).read_text(encoding="utf-8")

    ebay_start = source.index("ebay_cdp = ebay_cdp_url()")
    ebay_end = source.index("raise RuntimeError(", ebay_start)
    ebay_block = source[ebay_start:ebay_end]

    assert "--window-position=-32000,-32000" not in source
    assert "connect_ebay_cdp_context" in ebay_block
    assert "AUCTION_BROWSER_EBAY cdp=true" in ebay_block
    assert "ebay_storage_state_health(ebay_state)" in ebay_block
    assert "storage_state" in ebay_block
    assert "ebay_context_storage_state(" in ebay_block
    assert "open_ebay_jar_context(" in ebay_block
    assert "launch_persistent_context" not in ebay_block
    assert "profile_path(" not in ebay_block
    assert "LOCAL_CHROME_IGNORE_DEFAULT_ARGS" in source
    assert "https://www.ebay.com/" in source
    assert "reuse_browser=1" in source
    assert "connect_buyee_cdp_context" in source
    assert "stealth" not in source.casefold()


def test_local_chrome_strips_playwright_no_sandbox() -> None:
    """Railway Chromium may use --no-sandbox; local headed Chrome must not."""
    defaults = (
        Path(__file__).resolve().parents[1]
        / "auction_etl"
        / "browser"
        / "defaults.py"
    ).read_text(encoding="utf-8")
    runtime = (
        Path(__file__).resolve().parents[1]
        / "auction_etl"
        / "services"
        / "marketplace_browser_runtime.py"
    ).read_text(encoding="utf-8")

    assert "LOCAL_CHROME_IGNORE_DEFAULT_ARGS" in defaults
    assert '"--no-sandbox"' in defaults
    assert "--no-sandbox" in runtime
    assert "_CLOUD_CHROMIUM_ARGS" in runtime


def test_ebay_cdp_helper_contract_exists() -> None:
    """Expose the shared eBay CDP transport without wiring its callers yet."""
    root = Path(__file__).resolve().parents[1]
    helper = (root / "auction_etl" / "browser" / "ebay_cdp.py").read_text(
        encoding="utf-8"
    )

    assert 'CDP_URL_ENV = "AUCTION_EBAY_CDP_URL"' in helper
    assert 'DEFAULT_EBAY_PROFILE = "chrome-cdp-facerecords"' in helper
    assert "def ebay_cdp_url()" in helper
    assert "def ebay_profile_name()" in helper
    assert "def connect_ebay_cdp_context(" in helper
    assert "def open_ebay_jar_context(" in helper
    assert "def owner_health_cdp_url(" in helper
    assert "launch_persistent_context" not in helper
    assert "add_cookies" not in helper


@pytest.mark.parametrize(
    "name",
    (
        "",
        " ",
        ".",
        "..",
        "../escape",
        "nested/profile",
    ),
)
def test_profile_path_rejects_unsafe_names(
    name: str,
) -> None:
    """Keep profile names inside the configured root."""
    with pytest.raises(
        ValueError
    ):
        profile_path(
            name
        )
