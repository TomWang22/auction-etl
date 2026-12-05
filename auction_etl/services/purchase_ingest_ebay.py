"""Headed eBay purchase-history ingest into the My collection confirm queue."""

from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass, replace
from html import unescape
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlparse, urlunparse

from playwright.sync_api import sync_playwright

from auction_etl.browser.defaults import chrome_launch_window_args
from auction_etl.browser.ebay_cdp import (
    connect_ebay_cdp_context,
    ebay_cdp_url,
)
from auction_etl.browser.ebay_owner import EbayOwnerError, storage_state_path
from auction_etl.browser.manager import (
    DEFAULT_EBAY_STORAGE_STATE,
    ebay_context_storage_state,
    ebay_storage_state_health,
    is_ebay_waf_cookie,
)
from auction_etl.services.collection_import import (
    ParseResult,
    ParsedPurchase,
    ebay_title_is_promo,
    ebay_title_needs_history_fallback,
    parse_purchase_pages,
)
from auction_etl.services.purchase_ingest_state import PurchaseIngestState

logger = logging.getLogger(__name__)

EBAY_PURCHASE_HISTORY_URL = "https://www.ebay.com/mye/myebay/purchase"
DEFAULT_EBAY_PURCHASE_MAX_PAGES = 50
DEFAULT_EBAY_ORDER_DETAIL_CAP = 500
DEFAULT_EBAY_SIGNIN_WAIT_SECONDS = 600
_SIGNIN_WINDOW_LEFT = 80
_SIGNIN_WINDOW_TOP = 80

_PASSWORD_FALLBACK_TEXTS = (
    "Use password instead",
    "Use your password",
    "Sign in with password",
    "Continue with password",
    "Enter your password",
)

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


def page_looks_like_passkey_signin(page) -> bool:
    """True when eBay is offering passkey as the primary sign-in CTA."""

    try:
        body = str(page.locator("body").inner_text(timeout=2_000) or "")
    except Exception:
        return False
    folded = body.casefold()
    if "passkey" not in folded:
        return False
    return any(
        needle in folded
        for needle in (
            "sign in with a passkey",
            "continue with passkey",
            "use a passkey",
            "welcome back",
        )
    )


def open_ebay_password_signin(page) -> bool:
    """Open eBay's password fallback when stuck on a passkey-only screen.

    Playwright Chrome does not share the collector's passkey vault, so the
    blue passkey button is a dead end. Prefer the password path once.
    """

    def _click_first_matching(labels: tuple[str, ...], *, tag: str) -> bool:
        for label in labels:
            try:
                matches = page.get_by_text(label, exact=False)
                if matches.count() == 0:
                    continue
                matches.first.click(timeout=2_500)
                print(f"{tag} clicked={label!r}", flush=True)
                return True
            except Exception:
                continue
        return False

    if _click_first_matching(
        _PASSWORD_FALLBACK_TEXTS,
        tag="EBAY_SIGNIN_PASSWORD_FALLBACK",
    ):
        return True

    # Expand "Need help signing in?" then retry password links.
    for help_label in (
        "Need help signing in?",
        "Need help signing in",
        "More options",
        "Other options",
    ):
        try:
            help_matches = page.get_by_text(help_label, exact=False)
            if help_matches.count() == 0:
                continue
            help_matches.first.click(timeout=2_500)
            print(f"EBAY_SIGNIN_HELP clicked={help_label!r}", flush=True)
            page.wait_for_timeout(800)
            if _click_first_matching(
                _PASSWORD_FALLBACK_TEXTS,
                tag="EBAY_SIGNIN_PASSWORD_FALLBACK",
            ):
                return True
        except Exception:
            continue

    # Last resort: switch account to get the username → password form.
    if _click_first_matching(
        ("Switch accounts", "Switch account"),
        tag="EBAY_SIGNIN_SWITCH_ACCOUNT",
    ):
        return True
    return False


def ebay_purchase_chrome_args(
    base_args: tuple[str, ...] | list[str] | None = None,
) -> list[str]:
    """Headed Chrome args for purchase import: on-screen, no WebAuthn."""

    cleaned: list[str] = []
    feature_parts: list[str] = []
    for arg in list(base_args or ()):
        text = str(arg)
        if text.startswith("--window-position="):
            continue
        if text.startswith("--disable-features="):
            for part in text.split("=", 1)[-1].split(","):
                piece = part.strip()
                if piece and piece not in feature_parts:
                    feature_parts.append(piece)
            continue
        cleaned.append(text)
    if "WebAuthentication" not in feature_parts:
        feature_parts.append("WebAuthentication")
    cleaned.append("--disable-features=" + ",".join(feature_parts))
    cleaned.append("--window-position=80,80")
    return cleaned


def ebay_purchase_fallback_storage_state(
    state_file: Path,
) -> dict[str, Any] | None:
    """Jar cookies for the interactive fallback, or None to sign in fresh.

    Purchase import exists so the operator can sign in, so a missing, stale,
    or sensor-less jar warns and opens Chrome instead of failing. Stale
    Akamai sensors are dropped; eBay re-mints them on the first page.
    """

    if not state_file.is_file():
        print(
            f"EBAY_PURCHASE_JAR_WARNING reason=missing path={state_file} "
            "Sign in in the Chrome window; the jar is saved afterwards.",
            flush=True,
        )
        return None
    health = ebay_storage_state_health(state_file)
    try:
        storage = ebay_context_storage_state(state_file)
    except (
        AttributeError,
        OSError,
        TypeError,
        UnicodeError,
        ValueError,
    ):
        print(
            f"EBAY_PURCHASE_JAR_WARNING reason=unreadable path={state_file} "
            "Sign in in the Chrome window; the jar is saved afterwards.",
            flush=True,
        )
        return None
    if health["healthy"]:
        return storage
    cookies = storage.get("cookies")
    session_cookies = [
        cookie
        for cookie in (cookies if isinstance(cookies, list) else [])
        if isinstance(cookie, dict)
        and not is_ebay_waf_cookie(str(cookie.get("name") or ""))
    ]
    print(
        f"EBAY_PURCHASE_JAR_WARNING reason={health.get('error') or 'unhealthy'} "
        f"path={state_file} session_cookies={len(session_cookies)} "
        "Opening Chrome for sign-in recovery.",
        flush=True,
    )
    return {**storage, "cookies": session_cookies, "origins": []}


def reveal_ebay_owner_window(context, page) -> dict[str, Any]:
    """Move the owner's off-desktop Chrome window on-screen for sign-in.

    Returns the window id and prior bounds for restore_ebay_owner_window.
    """

    session = context.new_cdp_session(page)
    try:
        window = session.send("Browser.getWindowForTarget")
        window_id = window["windowId"]
        previous = dict(window.get("bounds") or {})
        if previous.get("windowState", "normal") != "normal":
            session.send(
                "Browser.setWindowBounds",
                {"windowId": window_id, "bounds": {"windowState": "normal"}},
            )
        session.send(
            "Browser.setWindowBounds",
            {
                "windowId": window_id,
                "bounds": {"left": _SIGNIN_WINDOW_LEFT, "top": _SIGNIN_WINDOW_TOP},
            },
        )
    finally:
        session.detach()
    page.bring_to_front()
    print(
        "EBAY_SIGNIN_WINDOW owner=revealed "
        f"left={_SIGNIN_WINDOW_LEFT} top={_SIGNIN_WINDOW_TOP}",
        flush=True,
    )
    return {"windowId": window_id, "bounds": previous}


def restore_ebay_owner_window(context, page, revealed: dict[str, Any]) -> None:
    """Park the owner window back where it was before sign-in."""

    previous = revealed.get("bounds") or {}
    state = previous.get("windowState", "normal")
    bounds = (
        {
            key: previous[key]
            for key in ("left", "top", "width", "height")
            if key in previous
        }
        if state == "normal"
        else {"windowState": state}
    )
    if not bounds:
        return
    session = context.new_cdp_session(page)
    try:
        session.send(
            "Browser.setWindowBounds",
            {"windowId": revealed["windowId"], "bounds": bounds},
        )
    finally:
        session.detach()


def wait_for_ebay_purchase_sign_in(
    page,
    *,
    purchase_url: str = EBAY_PURCHASE_HISTORY_URL,
    timeout_seconds: int = DEFAULT_EBAY_SIGNIN_WAIT_SECONDS,
    poll_ms: int = 3_000,
) -> bool:
    """Give the collector time to sign in in the headed Chrome window.

    Do **not** re-navigate while sign-in is open — that cancels passkey and
    password entry. Prefer the password fallback once; Playwright Chrome
    cannot use the collector's passkey vault.

    Returns True once purchase history is reachable without a sign-in URL.
    """

    del purchase_url  # kept for call-site compatibility; never reload mid-signin
    deadline = time.time() + max(0, int(timeout_seconds))
    password_nudge_attempted = False
    print(
        f"EBAY_SIGNIN_WAIT up_to={timeout_seconds}s "
        "Use password in the Chrome window (passkey usually fails here)…",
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
        if (
            not password_nudge_attempted
            and ebay_url_needs_signin(url)
            and page_looks_like_passkey_signin(page)
        ):
            password_nudge_attempted = True
            try:
                opened = open_ebay_password_signin(page)
            except Exception:
                logger.warning(
                    "eBay password fallback nudge failed",
                    exc_info=True,
                )
                opened = False
            if not opened:
                print(
                    "EBAY_SIGNIN_HINT open 'Need help signing in?' "
                    "→ Use password instead (do not rely on passkey)",
                    flush=True,
                )
        page.wait_for_timeout(max(500, int(poll_ms)))
    raise EbayOwnerError(
        "eBay purchase history still requires sign-in after waiting "
        f"{timeout_seconds}s. In the Chrome window use password "
        "(Need help signing in? → Use password instead), not passkey, "
        "then run Import eBay again."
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
    detail_external_ids = {key[1] for key in detail_keys if key[1]}
    detail_order_ids = {key[0] for key in detail_keys if key[0]}
    history_by_external_id: dict[str, ParsedPurchase] = {}
    history_by_order_id: dict[str, ParsedPurchase] = {}
    if history:
        history_parsed = parse_purchase_pages(history)
        history_by_external_id = {
            str(purchase.external_id or "").strip(): purchase
            for purchase in history_parsed.purchases
            if str(purchase.external_id or "").strip()
            and not ebay_title_needs_history_fallback(purchase.title)
        }
        history_by_order_id = {
            str(purchase.order_id or purchase.external_id or "").strip(): purchase
            for purchase in history_parsed.purchases
            if str(purchase.order_id or purchase.external_id or "").strip()
            and not ebay_title_needs_history_fallback(purchase.title)
        }
        if detail_keys:
            gap = [
                purchase
                for purchase in history_parsed.purchases
                if not ebay_title_is_promo(purchase.title)
                and (
                    str(purchase.order_id or "").strip(),
                    str(purchase.external_id or "").strip(),
                )
                not in detail_keys
                and str(purchase.external_id or "").strip()
                not in detail_external_ids
                # Order details already cover this checkout — do not add a
                # history twin with a stolen "More like this" title.
                and (
                    not str(purchase.order_id or "").strip()
                    or str(purchase.order_id or "").strip() not in detail_order_ids
                )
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
            parsed_parts.append(
                ParseResult(
                    source=history_parsed.source or "ebay",
                    purchases=tuple(
                        purchase
                        for purchase in history_parsed.purchases
                        if not ebay_title_is_promo(purchase.title)
                    ),
                    note=history_parsed.note,
                )
            )
    parsed = _merge_ebay_parse_results(parsed_parts)
    if history_by_external_id or history_by_order_id:
        repaired = []
        for purchase in parsed.purchases:
            if not ebay_title_needs_history_fallback(purchase.title):
                repaired.append(purchase)
                continue
            eid = str(purchase.external_id or "").strip()
            oid = str(purchase.order_id or "").strip()
            alt = history_by_external_id.get(eid) or history_by_order_id.get(oid)
            if alt is not None and not ebay_title_needs_history_fallback(alt.title):
                repaired.append(
                    replace(
                        purchase,
                        title=alt.title,
                        catalog_number=alt.catalog_number or purchase.catalog_number,
                        seller=purchase.seller or alt.seller,
                    )
                )
            else:
                repaired.append(purchase)
        parsed = ParseResult(
            source=parsed.source or "ebay",
            purchases=tuple(repaired),
            note=parsed.note,
        )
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
    """Open the live eBay owner (or an interactive jar fallback) and read purchases."""

    try:
        state_file = storage_state_path()
    except EbayOwnerError:
        state_file = DEFAULT_EBAY_STORAGE_STATE
    pages_html: list[str] = []
    detail_urls: list[str] = []
    seen_details: set[str] = set()
    detail_html: list[str] = []

    with sync_playwright() as playwright:
        # On-screen window + WebAuthn disabled: passkeys never work in this
        # Playwright Chrome, and the default off-desktop park hides the form.
        launch_args = ebay_purchase_chrome_args(chrome_launch_window_args())
        cdp_url = ebay_cdp_url()
        if cdp_url is not None:
            browser, context = connect_ebay_cdp_context(playwright, cdp_url)
            borrowed_browser = browser
        else:
            storage = ebay_purchase_fallback_storage_state(state_file)
            browser = playwright.chromium.launch(
                channel="chrome",
                headless=False,
                args=launch_args,
                ignore_default_args=["--no-sandbox"],
            )
            context = browser.new_context(storage_state=storage)
            borrowed_browser = None
        page = context.new_page()
        try:
            page.goto(purchase_url, wait_until="domcontentloaded", timeout=120_000)
            page.wait_for_timeout(2_500)
            if ebay_url_needs_signin(page.url):
                revealed: dict[str, Any] | None = None
                if borrowed_browser is not None:
                    try:
                        revealed = reveal_ebay_owner_window(context, page)
                    except Exception as error:
                        raise EbayOwnerError(
                            "eBay needs sign-in but the owner Chrome window "
                            "could not be brought on-screen. Restart it "
                            "visibly with AUCTION_CHROME_VISIBLE=1 "
                            ".venv/bin/python scripts/ensure_ebay_owner.py "
                            "(after stopping the running owner), then run "
                            "Import eBay again."
                        ) from error
                try:
                    wait_for_ebay_purchase_sign_in(
                        page,
                        purchase_url=purchase_url,
                        timeout_seconds=signin_wait_seconds,
                    )
                finally:
                    if revealed is not None:
                        try:
                            restore_ebay_owner_window(context, page, revealed)
                        except Exception:
                            logger.warning(
                                "Could not park the eBay owner window",
                                exc_info=True,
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
            try:
                page.close()
            except Exception:
                logger.warning("Could not close eBay purchase page", exc_info=True)
            if borrowed_browser is None:
                context.close()
                browser.close()

    return ingest_ebay_purchase_pages(
        pages_html,
        state,
        detail_pages=detail_html,
    )
