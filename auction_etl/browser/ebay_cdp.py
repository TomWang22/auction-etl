"""Shared CDP support for authenticated eBay browser access."""

from __future__ import annotations

import importlib
import os
from typing import Any

from playwright.sync_api import Browser, BrowserContext, Playwright

from auction_etl.browser import ebay_owner as _ebay_owner

# Streamlit keeps modules in sys.modules across script reruns. If ebay_owner was
# loaded before cdp_endpoint_is_ready existed, a plain from-import keeps failing
# until the process restarts — reload once when the symbol is missing.
if not hasattr(_ebay_owner, "cdp_endpoint_is_ready"):
    _ebay_owner = importlib.reload(_ebay_owner)

OWNER_PROTOCOL_VERSION = _ebay_owner.OWNER_PROTOCOL_VERSION
EbayOwnerError = _ebay_owner.EbayOwnerError
cdp_endpoint_is_ready = _ebay_owner.cdp_endpoint_is_ready
health = _ebay_owner.health


CDP_URL_ENV = "AUCTION_EBAY_CDP_URL"
EBAY_PROFILE_ENV = "AUCTION_EBAY_PROFILE"
DEFAULT_EBAY_PROFILE = "chrome-cdp-facerecords"


def owner_health_cdp_url() -> str | None:
    """Return the healthy headed owner's loopback CDP endpoint, if any."""

    try:
        payload = health()
    except EbayOwnerError:
        return None

    endpoint = payload.get("cdp_url")
    if (
        payload.get("protocol_version") != OWNER_PROTOCOL_VERSION
        or payload.get("cdp") is not True
        or payload.get("headless") is not False
        or not isinstance(endpoint, str)
        or not cdp_endpoint_is_ready(endpoint)
    ):
        return None
    return endpoint


def ebay_cdp_url() -> str | None:
    """Return the explicit eBay CDP endpoint, else the live owner's.

    Refresh and crawl children never inherit ``AUCTION_EBAY_CDP_URL``; asking
    the owner keeps them on its live profile instead of the jar fallback.
    """

    value = os.environ.get(CDP_URL_ENV, "").strip()
    if value:
        return value
    return owner_health_cdp_url()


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


def open_ebay_jar_context(
    playwright: Playwright,
    *,
    headless: bool,
    launch_options: dict[str, Any],
    context_options: dict[str, Any],
    storage_state: dict[str, Any],
    browser: Browser | None = None,
) -> tuple[BrowserContext, Browser]:
    """Open an ephemeral headed context seeded from the eBay jar.

    Never launch the owner's persistent profile here: that profile is the
    source of truth, the owner may hold its lock, and jar cookies must not
    overwrite its fresher session.
    """

    if headless:
        raise ValueError("eBay jar fallback must be headed.")

    if browser is None or not browser.is_connected():
        options = dict(launch_options)
        options["headless"] = False
        browser = playwright.chromium.launch(**options)

    context = browser.new_context(
        **context_options,
        storage_state=storage_state,
    )
    return context, browser
