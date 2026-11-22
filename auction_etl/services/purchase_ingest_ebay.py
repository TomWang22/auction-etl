"""Headed eBay purchase-history ingest into the My collection confirm queue."""

from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass
from html import unescape
from urllib.parse import urljoin, urlparse, urlunparse

from auction_etl.browser.ebay_owner import EbayOwnerError
from auction_etl.services.collection_import import ParseResult, parse_purchase_pages
from auction_etl.services.purchase_ingest_state import PurchaseIngestState

logger = logging.getLogger(__name__)

EBAY_PURCHASE_HISTORY_URL = "https://www.ebay.com/mye/myebay/purchase"
DEFAULT_EBAY_PURCHASE_MAX_PAGES = 50
DEFAULT_EBAY_ORDER_DETAIL_CAP = 500
DEFAULT_EBAY_SIGNIN_WAIT_SECONDS = 300

_ORDER_DETAIL_HREF_RE = re.compile(
    r"""(?:href|data-href)\s*=\s*["']([^"']*(?:
        ViewOrderDetails|
        FetchOrderDetails|
        /vod/|
        /ord/(?:show|details)|
        /mesh/ord/
    )[^"']*)["']""",
    re.IGNORECASE | re.VERBOSE,
)
_ORDER_DETAIL_TEXT_RE = re.compile(
    r"""<a\b[^>]+href\s*=\s*["']([^"']+)["'][^>]*>\s*View\s+order\s+details\s*</a>""",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class EbayPurchaseIngestResult:
    """Outcome of one headed eBay purchase-history pass."""

    pages_fetched: int
    detail_pages_fetched: int
    parsed: ParseResult
    skipped_dismissed_orders: tuple[str, ...]
    note: str


def ebay_url_needs_signin(url: str | None) -> bool:
    """True when the browser is still on an eBay sign-in challenge."""

    text = str(url or "").casefold()
    if not text:
        return False
    return "signin" in text or "login" in text


def wait_for_ebay_purchase_sign_in(
    page,
    *,
    purchase_url: str = EBAY_PURCHASE_HISTORY_URL,
    timeout_seconds: int = DEFAULT_EBAY_SIGNIN_WAIT_SECONDS,
    poll_ms: int = 3_000,
) -> bool:
    """Give the collector time to sign in in the headed Chrome window.

    Returns True once purchase history is reachable without a sign-in URL.
    """

    deadline = time.time() + max(0, int(timeout_seconds))
    print(
        f"EBAY_SIGNIN_WAIT up_to={timeout_seconds}s "
        "Sign in in the Chrome window if asked…",
        flush=True,
    )
    while True:
        url = page.url or ""
        if not ebay_url_needs_signin(url) and "purchase" in url.casefold():
            print(f"EBAY_SIGNIN_OK url={url[:120]}", flush=True)
            return True
        if time.time() >= deadline:
            break
        remaining = int(max(0, deadline - time.time()))
        print(
            f"EBAY_SIGNIN_WAITING remaining={remaining}s url={url[:100]}",
            flush=True,
        )
        page.wait_for_timeout(max(500, int(poll_ms)))
        # If still stuck on sign-in, nudge back toward purchase history.
        if ebay_url_needs_signin(page.url or ""):
            try:
                page.goto(
                    purchase_url,
                    wait_until="domcontentloaded",
                    timeout=60_000,
                )
            except Exception:
                logger.warning(
                    "eBay sign-in wait navigation failed",
                    exc_info=True,
                )
    raise EbayOwnerError(
        "eBay purchase history still requires sign-in after waiting "
        f"{timeout_seconds}s. Finish sign-in in the Chrome window, then "
        "run Import eBay again."
    )


def filter_dismissed_ebay_purchases(
    parsed: ParseResult,
    state: PurchaseIngestState,
) -> tuple[ParseResult, tuple[str, ...]]:
    """Drop purchases whose order_id was dismissed by the collector."""

    skipped: list[str] = []
    kept = []
    for purchase in parsed.purchases:
        order_id = str(purchase.order_id or "").strip()
        if order_id and order_id in state.dismissed_ebay_order_ids:
            skipped.append(order_id)
            continue
        kept.append(purchase)
    return (
        ParseResult(
            source=parsed.source or "ebay",
            purchases=tuple(kept),
            note=parsed.note,
        ),
        tuple(dict.fromkeys(skipped)),
    )


def normalize_ebay_order_detail_url(raw: str, *, base: str = EBAY_PURCHASE_HISTORY_URL) -> str | None:
    """Return an absolute eBay order-details URL, or None if not usable."""

    text = unescape(str(raw or "").strip())
    if not text or text.startswith("#") or text.lower().startswith("javascript:"):
        return None
    absolute = urljoin(base, text)
    parsed = urlparse(absolute)
    host = (parsed.hostname or "").casefold()
    if not host.endswith("ebay.com"):
        return None
    path = (parsed.path or "").casefold()
    query = (parsed.query or "").casefold()
    blob = f"{path}?{query}"
    markers = (
        "vieworderdetails",
        "fetchorderdetails",
        "/vod/",
        "/ord/show",
        "/ord/details",
        "/mesh/ord/",
    )
    if not any(marker in blob for marker in markers):
        return None
    return urlunparse(
        (parsed.scheme or "https", parsed.netloc, parsed.path, "", parsed.query, "")
    )


def discover_ebay_order_detail_urls(
    html: str,
    *,
    base: str = EBAY_PURCHASE_HISTORY_URL,
) -> tuple[str, ...]:
    """Collect View-order-details links from one purchase-history page."""

    text = html or ""
    found: list[str] = []
    seen: set[str] = set()
    for pattern in (_ORDER_DETAIL_TEXT_RE, _ORDER_DETAIL_HREF_RE):
        for match in pattern.finditer(text):
            absolute = normalize_ebay_order_detail_url(match.group(1), base=base)
            if absolute is None or absolute in seen:
                continue
            seen.add(absolute)
            found.append(absolute)
    return tuple(found)


def _merge_ebay_parse_results(
    results: list[ParseResult],
) -> ParseResult:
    """Merge per-page ParseResults without concatenating HTML first."""

    purchases = []
    seen: set[tuple[str, str]] = set()
    notes: list[str] = []
    for result in results:
        if result.note:
            notes.append(result.note)
        for purchase in result.purchases:
            key = (
                str(purchase.order_id or "").strip(),
                str(purchase.external_id or "").strip(),
            )
            if key in seen:
                continue
            seen.add(key)
            purchases.append(purchase)
    return ParseResult(
        source="ebay",
        purchases=tuple(purchases),
        note="; ".join(notes),
    )


def ingest_ebay_purchase_pages(
    pages: list[str] | tuple[str, ...],
    state: PurchaseIngestState,
    *,
    detail_pages: list[str] | tuple[str, ...] | None = None,
) -> EbayPurchaseIngestResult:
    """Parse history pages plus optional order-detail HTML into a confirm queue.

    Each order-detail page is parsed on its own so item/shipping/tax for one
    order cannot bleed into another. History pages fill gaps only.
    """

    history = list(pages)
    details = list(detail_pages or ())
    parsed_parts: list[ParseResult] = []
    for detail in details:
        part = parse_purchase_pages([detail])
        if part.purchases:
            parsed_parts.append(part)
    detail_keys = {
        (
            str(purchase.order_id or "").strip(),
            str(purchase.external_id or "").strip(),
        )
        for part in parsed_parts
        for purchase in part.purchases
    }
    if history:
        history_parsed = parse_purchase_pages(history)
        if detail_keys:
            gap = [
                purchase
                for purchase in history_parsed.purchases
                if (
                    str(purchase.order_id or "").strip(),
                    str(purchase.external_id or "").strip(),
                )
                not in detail_keys
                and str(purchase.external_id or "").strip()
                not in {key[1] for key in detail_keys if key[1]}
            ]
            if gap:
                parsed_parts.append(
                    ParseResult(
                        source="ebay",
                        purchases=tuple(gap),
                        note=history_parsed.note,
                    )
                )
        else:
            parsed_parts.append(history_parsed)
    parsed = _merge_ebay_parse_results(parsed_parts)
    filtered, skipped = filter_dismissed_ebay_purchases(parsed, state)
    note = (
        f"pages={len(history)}; details={len(details)}; "
        f"purchases={len(filtered.purchases)}; "
        f"dismissed_orders={len(skipped)}"
    )
    return EbayPurchaseIngestResult(
        pages_fetched=len(history),
        detail_pages_fetched=len(details),
        parsed=filtered,
        skipped_dismissed_orders=skipped,
        note=note,
    )


def _purchase_page_fingerprint(html: str) -> str:
    """Stable token set so SPA 'Next' clicks that do nothing can be detected."""

    urls = discover_ebay_order_detail_urls(html)
    if urls:
        return "|".join(urls)
    order_ids = re.findall(
        r"Order number:\s*([0-9]{2}-[0-9]{5}-[0-9]{5})",
        html or "",
        flags=re.IGNORECASE,
    )
    return "|".join(order_ids)


def _click_purchase_next(page: object) -> bool:
    """Advance one purchase-history page. Return False when pagination ends."""

    selectors = (
        "a[aria-label*='Go to next page' i]",
        "button[aria-label*='Go to next page' i]",
        "a[aria-label*='Next page' i]",
        "button[aria-label*='Next page' i]",
        "a[aria-label*='Next' i]",
        "button[aria-label*='Next' i]",
        "a.pagination__next",
        "a[rel='next']",
        "nav[aria-label*='Pagination' i] a:has-text('Next')",
    )
    before_html = ""
    try:
        before_html = page.content()  # type: ignore[attr-defined]
    except Exception:
        before_html = ""
    before_fp = _purchase_page_fingerprint(before_html)
    for selector in selectors:
        locator = page.locator(selector)  # type: ignore[attr-defined]
        try:
            if locator.count() == 0:
                continue
            target = locator.first
            if not target.is_enabled() or not target.is_visible():
                continue
            disabled = (target.get_attribute("aria-disabled") or "").casefold()
            if disabled in {"true", "1"}:
                continue
            target.click(timeout=5_000)
            page.wait_for_timeout(2_500)  # type: ignore[attr-defined]
            after_html = page.content()  # type: ignore[attr-defined]
            after_fp = _purchase_page_fingerprint(after_html)
            if after_fp and after_fp != before_fp:
                return True
        except Exception:
            continue
    return False


def fetch_ebay_purchases_headed(
    *,
    state: PurchaseIngestState,
    max_pages: int = DEFAULT_EBAY_PURCHASE_MAX_PAGES,
    purchase_url: str = EBAY_PURCHASE_HISTORY_URL,
    fetch_order_details: bool = True,
    max_order_details: int = DEFAULT_EBAY_ORDER_DETAIL_CAP,
    signin_wait_seconds: int = DEFAULT_EBAY_SIGNIN_WAIT_SECONDS,
) -> EbayPurchaseIngestResult:
    """Open the eBay storage-state browser and read all purchase + order pages."""

    from playwright.sync_api import sync_playwright

    from auction_etl.browser.defaults import chrome_launch_window_args
    from auction_etl.browser.ebay_owner import storage_state_path
    from auction_etl.browser.manager import (
        DEFAULT_EBAY_STORAGE_STATE,
        ebay_context_storage_state,
    )

    try:
        state_file = storage_state_path()
    except EbayOwnerError:
        state_file = DEFAULT_EBAY_STORAGE_STATE
    if not state_file.is_file():
        raise EbayOwnerError(
            "eBay storage-state jar missing at "
            f"{state_file}. Export it with "
            "scripts/export_ebay_storage_state.py first."
        )
    storage = ebay_context_storage_state(state_file)
    pages_html: list[str] = []
    detail_urls: list[str] = []
    seen_details: set[str] = set()
    detail_html: list[str] = []

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            channel="chrome",
            headless=False,
            args=list(chrome_launch_window_args()),
            ignore_default_args=["--no-sandbox"],
        )
        context = browser.new_context(storage_state=storage)
        page = context.new_page()
        try:
            page.goto(purchase_url, wait_until="domcontentloaded", timeout=120_000)
            page.wait_for_timeout(2_500)
            if ebay_url_needs_signin(page.url):
                wait_for_ebay_purchase_sign_in(
                    page,
                    purchase_url=purchase_url,
                    timeout_seconds=signin_wait_seconds,
                )
                # Persist a fresh jar so the next run skips the wait.
                try:
                    context.storage_state(path=str(state_file))
                    print(f"EBAY_JAR_REFRESHED {state_file}", flush=True)
                except Exception:
                    logger.warning(
                        "Could not refresh eBay storage-state jar after sign-in",
                        exc_info=True,
                    )
            for index in range(max(1, max_pages)):
                html = page.content()
                pages_html.append(html)
                for url in discover_ebay_order_detail_urls(html, base=page.url):
                    if url in seen_details:
                        continue
                    seen_details.add(url)
                    detail_urls.append(url)
                if index + 1 >= max_pages:
                    break
                if not _click_purchase_next(page):
                    break

            if fetch_order_details:
                print(
                    f"EBAY_PURCHASE_DETAILS queued={len(detail_urls)} "
                    f"cap={max_order_details}",
                    flush=True,
                )
                for index, url in enumerate(
                    detail_urls[: max(0, max_order_details)],
                    start=1,
                ):
                    try:
                        print(
                            f"EBAY_PURCHASE_DETAIL {index}/{min(len(detail_urls), max_order_details)} "
                            f"{url[:120]}",
                            flush=True,
                        )
                        response = page.goto(
                            url,
                            wait_until="domcontentloaded",
                            timeout=45_000,
                        )
                        page.wait_for_timeout(1_200)
                        if response is not None and response.status >= 400:
                            logger.warning(
                                "eBay order detail HTTP %s for %s",
                                response.status,
                                url,
                            )
                            continue
                        if "signin" in (page.url or "").casefold():
                            logger.warning(
                                "eBay order detail hit sign-in for %s",
                                url,
                            )
                            break
                        detail_html.append(page.content())
                    except Exception:
                        logger.exception("Failed loading eBay order detail %s", url)
        finally:
            context.close()
            browser.close()

    return ingest_ebay_purchase_pages(
        pages_html,
        state,
        detail_pages=detail_html,
    )
