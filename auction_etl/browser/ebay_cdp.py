"""Shared CDP support for authenticated eBay browser access."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from playwright.sync_api import Browser, BrowserContext, Playwright


CDP_URL_ENV = "AUCTION_EBAY_CDP_URL"
EBAY_PROFILE_ENV = "AUCTION_EBAY_PROFILE"
DEFAULT_EBAY_PROFILE = "chrome-cdp-facerecords"


def ebay_cdp_url() -> str | None:
    """Return the configured local eBay CDP endpoint."""

    value = os.environ.get(CDP_URL_ENV, "").strip()
    return value or None


def ebay_profile_name() -> str:
    """Return the production eBay browser-profile name."""

    value = os.environ.get(EBAY_PROFILE_ENV, DEFAULT_EBAY_PROFILE).strip()
    return value or DEFAULT_EBAY_PROFILE


def connect_ebay_cdp_context(
    playwright: Playwright,
    endpoint_url: str,
) -> tuple[Browser, BrowserContext]:
    """Connect to the existing eBay CDP browser context."""

    browser = playwright.chromium.connect_over_cdp(endpoint_url)
    contexts = browser.contexts
    if len(contexts) != 1:
        raise RuntimeError(
            "Expected exactly one browser context from eBay CDP; "
            f"found {len(contexts)}."
        )
    return browser, contexts[0]


def open_ebay_context(
    playwright: Playwright,
    *,
    profile_dir: Path,
    headless: bool,
    launch_options: dict[str, Any],
    storage_state: dict[str, Any] | None,
) -> tuple[BrowserContext, bool, Browser | None]:
    """Open eBay via CDP when configured, otherwise launch locally."""

    endpoint_url = ebay_cdp_url()
    if endpoint_url is not None:
        browser, context = connect_ebay_cdp_context(playwright, endpoint_url)
        return context, False, browser

    if headless:
        raise ValueError("eBay persistent browser fallback must be headed.")

    options = dict(launch_options)
    options["user_data_dir"] = str(profile_dir)
    options["headless"] = False

    context = playwright.chromium.launch_persistent_context(**options)

    if storage_state is not None:
        cookies = storage_state.get("cookies")
        if isinstance(cookies, list) and cookies:
            context.add_cookies(cookies)

    return context, True, None
