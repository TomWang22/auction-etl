"""Headed Buyee package-PDF ingest into the My collection confirm queue."""

from __future__ import annotations

import logging
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from auction_etl.services.collection_import import (
    ParseResult,
    extract_pdf_text,
    parse_purchase_pages,
)
from auction_etl.services.purchase_ingest_discovery import (
    BuyeePackageRef,
    billable_buyee_packages,
    parse_buyee_mybaggages_html,
)
from auction_etl.services.purchase_ingest_state import (
    PurchaseIngestState,
    is_dismissed,
)

logger = logging.getLogger(__name__)

BUYEE_MYBAGGAGES_URL = "https://buyee.jp/mybaggages?lang=default"
# Default mybaggages lands on empty "In Storage". Delivery is /shipped/1;
# pagination is ?page=N (not /shipped/2 — that 404s).
BUYEE_MYBAGGAGES_DELIVERY_URL = (
    "https://buyee.jp/mybaggages/shipped/1?term=0&page=1&lang=default"
)
DEFAULT_BUYEE_SHIPPED_MAX_PAGES = 40
DEFAULT_BUYEE_SIGNIN_WAIT_SECONDS = 600

# Match scripts/verify_buyee_session.py AUTH_MARKERS.
_BUYEE_AUTH_MARKERS = (
    "/signup/login",
    "/signup/twofactor",
    "/signin",
    "/login",
    "/captcha",
    "twofactor",
)


class BuyeeSignInError(RuntimeError):
    """Buyee headed ingest still needs sign-in after waiting."""


def buyee_shipped_list_url(page_number: int = 1) -> str:
    """Return one Delivery list URL (`/shipped/1?term=0&page=N`)."""

    page = max(1, int(page_number))
    return (
        "https://buyee.jp/mybaggages/shipped/1"
        f"?term=0&page={page}&lang=default"
    )


def buyee_url_needs_signin(url: str | None) -> bool:
    """True when the browser is on a Buyee login / 2FA / captcha URL."""

    lowered = str(url or "").casefold()
    if not lowered:
        return False
    return any(marker in lowered for marker in _BUYEE_AUTH_MARKERS)


def buyee_html_needs_signin(html: str, url: str | None = None) -> bool:
    """True when the page is a login shell or empty unauthenticated stub."""

    if buyee_url_needs_signin(url):
        return True
    text = str(html or "")
    folded = text.casefold()
    if "<title>login" in folded or "title>login /" in folded:
        return True
    # Empty SPA shell (head-only) on mybaggages — not a real Delivery card list.
    if "/mybaggages" in str(url or "").casefold() and len(text) < 3_000:
        if "k2" not in folded and "pdfoutput" not in folded:
            return True
    return False


def buyee_page_looks_authenticated(url: str | None, html: str = "") -> bool:
    """True once Buyee is past login and on a member page."""

    if buyee_html_needs_signin(html, url):
        return False
    lowered = str(url or "").casefold()
    if "buyee.jp" not in lowered:
        return False
    return (
        "/mybaggages" in lowered
        or "/myorders" in lowered
        or "/mypage" in lowered
    )


def buyee_storage_state_path(profile_dir: Path | None = None) -> Path:
    """Return the Buyee Playwright storage-state jar path."""

    for key in ("AUCTION_BUYEE_STORAGE_STATE", "BUYEE_STORAGE_STATE_FILE"):
        raw = os.environ.get(key, "").strip()
        if raw:
            return Path(raw).expanduser()
    if profile_dir is None:
        from auction_etl.browser.buyee_cdp import buyee_profile_name
        from auction_etl.browser.profiles import profile_path

        profile_dir = profile_path(buyee_profile_name())
    return (
        Path(profile_dir)
        / ".auction-etl"
        / "private"
        / "buyee-storage-state.json"
    )


def buyee_package_chrome_args(
    base_args: tuple[str, ...] | list[str] | None = None,
) -> list[str]:
    """Headed Chrome args for package import: on-screen for sign-in."""

    cleaned: list[str] = []
    for arg in list(base_args or ()):
        text = str(arg)
        if text.startswith("--window-position="):
            continue
        cleaned.append(text)
    cleaned.append("--window-position=80,80")
    return cleaned


def wait_for_buyee_package_sign_in(
    page,
    *,
    timeout_seconds: int = DEFAULT_BUYEE_SIGNIN_WAIT_SECONDS,
    poll_ms: int = 3_000,
) -> bool:
    """Give the collector time to sign in in the headed Chrome window.

    Do **not** re-navigate while sign-in is open — that cancels Google / Buyee
    login mid-entry. Returns True once a member page is reachable.
    """

    deadline = time.time() + max(0, int(timeout_seconds))
    print(
        f"BUYEE_SIGNIN_WAIT up_to={timeout_seconds}s "
        "Log in in the Chrome window (Google captcha / password OK)…",
        flush=True,
    )
    while True:
        url = page.url or ""
        try:
            html = page.content()
        except Exception:
            html = ""
        if buyee_page_looks_authenticated(url, html):
            print(f"BUYEE_SIGNIN_OK url={url[:120]}", flush=True)
            return True
        if time.time() >= deadline:
            break
        remaining = int(max(0, deadline - time.time()))
        print(
            f"BUYEE_SIGNIN_WAITING remaining={remaining}s url={url[:100]}",
            flush=True,
        )
        page.wait_for_timeout(max(500, int(poll_ms)))
    raise BuyeeSignInError(
        "Buyee Delivery still requires sign-in after waiting "
        f"{timeout_seconds}s. Log in in the Chrome window, then run "
        "Sync Buyee again."
    )


@dataclass(frozen=True)
class BuyeePackageIngestResult:
    """Outcome of one headed Buyee package ingest pass."""

    packages_seen: tuple[BuyeePackageRef, ...]
    packages_fetched: tuple[str, ...]
    packages_skipped_dismissed: tuple[str, ...]
    packages_skipped_not_billable: tuple[str, ...]
    packages_failed: tuple[str, ...]
    parsed: ParseResult
    note: str


def select_packages_for_ingest(
    packages: tuple[BuyeePackageRef, ...] | list[BuyeePackageRef],
    state: PurchaseIngestState,
    *,
    force: bool = False,
) -> tuple[BuyeePackageRef, ...]:
    """Return billable packages that are not dismissed (and not yet ingested unless force)."""

    selected: list[BuyeePackageRef] = []
    for package in billable_buyee_packages(packages):
        if is_dismissed(state, package.package_id):
            continue
        if (
            not force
            and package.package_id in state.ingested_package_ids
        ):
            continue
        selected.append(package)
    return tuple(selected)


def parse_results_from_package_pdfs(
    pdf_by_package_id: dict[str, bytes],
) -> ParseResult:
    """Run existing Buyee PDF readers over downloaded package invoices."""

    pages: list[str] = []
    for package_id, raw in pdf_by_package_id.items():
        try:
            text = extract_pdf_text(raw)
        except ValueError as exc:
            logger.warning(
                "Buyee package %s PDF unreadable: %s",
                package_id,
                exc,
            )
            continue
        if text.strip():
            pages.append(text)
    if not pages:
        return ParseResult(
            source="buyee",
            purchases=(),
            note="No readable Buyee package PDFs.",
        )
    return parse_purchase_pages(pages)


def ingest_buyee_packages_from_html_and_pdfs(
    *,
    mybaggages_html: str,
    pdf_fetcher: Callable[[BuyeePackageRef], bytes | None],
    state: PurchaseIngestState,
    force: bool = False,
) -> BuyeePackageIngestResult:
    """Pure orchestration: parse list HTML, fetch PDFs, parse bills."""

    packages = parse_buyee_mybaggages_html(mybaggages_html)
    billable = billable_buyee_packages(packages)
    not_billable = tuple(
        pkg.package_id
        for pkg in packages
        if not pkg.billable
    )
    dismissed = tuple(
        pkg.package_id
        for pkg in billable
        if is_dismissed(state, pkg.package_id)
    )
    selected = select_packages_for_ingest(packages, state, force=force)

    pdf_by_id: dict[str, bytes] = {}
    failed: list[str] = []
    for package in selected:
        try:
            payload = pdf_fetcher(package)
        except Exception:
            logger.exception(
                "Failed downloading Buyee package PDF %s",
                package.package_id,
            )
            failed.append(package.package_id)
            continue
        if not payload:
            failed.append(package.package_id)
            continue
        pdf_by_id[package.package_id] = payload

    parsed = parse_results_from_package_pdfs(pdf_by_id)
    fetched = tuple(pdf_by_id.keys())
    note_parts = [
        f"seen={len(packages)}",
        f"fetched={len(fetched)}",
        f"purchases={len(parsed.purchases)}",
    ]
    if dismissed:
        note_parts.append(f"dismissed={len(dismissed)}")
    if not_billable:
        note_parts.append(f"not_shipped={len(not_billable)}")
    if failed:
        note_parts.append(f"failed={len(failed)}")
    return BuyeePackageIngestResult(
        packages_seen=packages,
        packages_fetched=fetched,
        packages_skipped_dismissed=dismissed,
        packages_skipped_not_billable=not_billable,
        packages_failed=tuple(failed),
        parsed=parsed,
        note="; ".join(note_parts),
    )


def fetch_buyee_packages_headed(
    *,
    state: PurchaseIngestState,
    force: bool = False,
    mybaggages_url: str = BUYEE_MYBAGGAGES_DELIVERY_URL,
    max_shipped_pages: int = DEFAULT_BUYEE_SHIPPED_MAX_PAGES,
    signin_wait_seconds: int = DEFAULT_BUYEE_SIGNIN_WAIT_SECONDS,
) -> BuyeePackageIngestResult:
    """Open the Buyee owner browser, list packages, download invoice PDFs.

    If Buyee asks to sign in, keeps Chrome open up to ``signin_wait_seconds``
    so the collector can finish login, then resumes Delivery ingest.
    """

    from playwright.sync_api import sync_playwright

    from auction_etl.browser.buyee_cdp import (
        buyee_profile_name,
        open_buyee_context,
    )
    from auction_etl.browser.defaults import chrome_launch_window_args
    from auction_etl.browser.profiles import profile_path
    from auction_etl.services.purchase_ingest_discovery import (
        parse_buyee_mybaggages_html,
    )

    profile_dir = profile_path(buyee_profile_name())
    jar_path = buyee_storage_state_path(profile_dir)
    launch_args = buyee_package_chrome_args(chrome_launch_window_args())

    with sync_playwright() as playwright:
        context, owns_context, browser = open_buyee_context(
            playwright,
            profile_dir=profile_dir,
            headless=False,
            launch_options={
                "channel": "chrome",
                "args": launch_args,
                "ignore_default_args": ["--no-sandbox"],
            },
        )

        page = context.pages[0] if context.pages else context.new_page()
        html_parts: list[str] = []
        seen_package_ids: set[str] = set()
        signed_in_this_run = False

        def _download(package: BuyeePackageRef) -> bytes | None:
            response = context.request.get(package.pdf_url, timeout=120_000)
            if not response.ok:
                logger.warning(
                    "Buyee PDF %s HTTP %s",
                    package.package_id,
                    response.status,
                )
                return None
            body = response.body()
            return body if body.startswith(b"%PDF") else None

        def _ensure_signed_in(first_url: str) -> None:
            nonlocal signed_in_this_run
            page.goto(first_url, wait_until="domcontentloaded", timeout=120_000)
            page.wait_for_timeout(2_000)
            html = page.content()
            if not buyee_html_needs_signin(html, page.url):
                return
            wait_for_buyee_package_sign_in(
                page,
                timeout_seconds=signin_wait_seconds,
            )
            signed_in_this_run = True
            # After login, land on Delivery again (do not reload mid-login).
            page.goto(first_url, wait_until="domcontentloaded", timeout=120_000)
            page.wait_for_timeout(2_500)
            try:
                jar_path.parent.mkdir(parents=True, exist_ok=True)
                context.storage_state(path=str(jar_path))
                print(f"BUYEE_JAR_REFRESHED {jar_path}", flush=True)
            except Exception:
                logger.warning(
                    "Could not refresh Buyee storage-state jar after sign-in",
                    exc_info=True,
                )

        try:
            # Delivery pagination is ?page=1, ?page=2, … under /shipped/1
            # (path /shipped/2 404s — always keep /shipped/1 and bump page=).
            for page_number in range(1, max(1, max_shipped_pages) + 1):
                if (
                    page_number == 1
                    and mybaggages_url
                    and "page=" in mybaggages_url
                    and "/shipped/" in mybaggages_url
                ):
                    url = mybaggages_url
                else:
                    url = buyee_shipped_list_url(page_number)
                print(
                    f"BUYEE_SHIPPED_PAGE page={page_number} url={url}",
                    flush=True,
                )
                if page_number == 1:
                    _ensure_signed_in(url)
                else:
                    page.goto(
                        url, wait_until="domcontentloaded", timeout=120_000
                    )
                    page.wait_for_timeout(2_000)
                if "/shipped" not in (page.url or ""):
                    delivery = page.locator("a:has-text('Delivery')").first
                    try:
                        if delivery.count():
                            delivery.click(timeout=5_000)
                            page.wait_for_timeout(2_000)
                    except Exception:
                        logger.warning(
                            "Buyee Delivery tab click failed; parsing current page",
                            exc_info=True,
                        )
                if "errors/404" in (page.url or ""):
                    break
                # Mid-pagination login expiry — wait once more, then retry page.
                html = page.content()
                if buyee_html_needs_signin(html, page.url):
                    wait_for_buyee_package_sign_in(
                        page,
                        timeout_seconds=signin_wait_seconds,
                    )
                    signed_in_this_run = True
                    page.goto(
                        url, wait_until="domcontentloaded", timeout=120_000
                    )
                    page.wait_for_timeout(2_500)
                    html = page.content()
                packages = parse_buyee_mybaggages_html(html)
                new_ids = {
                    pkg.package_id
                    for pkg in packages
                    if pkg.package_id not in seen_package_ids
                }
                print(
                    f"BUYEE_SHIPPED_PAGE page={page_number} "
                    f"packages={len(packages)} new={len(new_ids)}",
                    flush=True,
                )
                if not packages:
                    break
                if not new_ids and html_parts:
                    # Same card set as a prior page — Delivery pagination ended.
                    break
                seen_package_ids.update(pkg.package_id for pkg in packages)
                html_parts.append(html)

            combined_html = "\n".join(html_parts) if html_parts else ""
            result = ingest_buyee_packages_from_html_and_pdfs(
                mybaggages_html=combined_html,
                pdf_fetcher=_download,
                state=state,
                force=force,
            )
            if signed_in_this_run and result.note:
                result = BuyeePackageIngestResult(
                    packages_seen=result.packages_seen,
                    packages_fetched=result.packages_fetched,
                    packages_skipped_dismissed=result.packages_skipped_dismissed,
                    packages_skipped_not_billable=result.packages_skipped_not_billable,
                    packages_failed=result.packages_failed,
                    parsed=result.parsed,
                    note=f"{result.note}; signed_in=1",
                )
            return result
        finally:
            if owns_context:
                context.close()
            elif browser is not None:
                # CDP-connected browser: leave the owner Chrome running.
                pass
