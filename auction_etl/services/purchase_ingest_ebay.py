"""Headed eBay purchase-history ingest into the My collection confirm queue."""

from __future__ import annotations

import logging
from dataclasses import dataclass

from auction_etl.services.collection_import import ParseResult, parse_purchase_pages
from auction_etl.services.purchase_ingest_state import PurchaseIngestState

logger = logging.getLogger(__name__)

EBAY_PURCHASE_HISTORY_URL = "https://www.ebay.com/mye/myebay/purchase"


@dataclass(frozen=True)
class EbayPurchaseIngestResult:
    """Outcome of one headed eBay purchase-history pass."""

    pages_fetched: int
    parsed: ParseResult
    skipped_dismissed_orders: tuple[str, ...]
    note: str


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


def ingest_ebay_purchase_pages(
    pages: list[str] | tuple[str, ...],
    state: PurchaseIngestState,
) -> EbayPurchaseIngestResult:
    """Parse saved/headed purchase-history HTML pages into a confirm queue."""

    parsed = parse_purchase_pages(list(pages))
    filtered, skipped = filter_dismissed_ebay_purchases(parsed, state)
    note = (
        f"pages={len(pages)}; purchases={len(filtered.purchases)}; "
        f"dismissed_orders={len(skipped)}"
    )
    return EbayPurchaseIngestResult(
        pages_fetched=len(pages),
        parsed=filtered,
        skipped_dismissed_orders=skipped,
        note=note,
    )


def fetch_ebay_purchases_headed(
    *,
    state: PurchaseIngestState,
    max_pages: int = 3,
    purchase_url: str = EBAY_PURCHASE_HISTORY_URL,
) -> EbayPurchaseIngestResult:
    """Open the eBay storage-state browser and read purchase history pages."""

    from playwright.sync_api import sync_playwright

    from auction_etl.browser.defaults import chrome_launch_window_args
    from auction_etl.browser.ebay_owner import storage_state_path
    from auction_etl.browser.manager import ebay_context_storage_state

    state_file = storage_state_path()
    storage = ebay_context_storage_state(state_file)
    pages_html: list[str] = []

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            headless=False,
            args=list(chrome_launch_window_args()),
            ignore_default_args=["--no-sandbox"],
        )
        context = browser.new_context(storage_state=storage)
        page = context.new_page()
        try:
            page.goto(purchase_url, wait_until="domcontentloaded", timeout=120_000)
            page.wait_for_timeout(2_500)
            for index in range(max(1, max_pages)):
                pages_html.append(page.content())
                if index + 1 >= max_pages:
                    break
                next_link = page.locator(
                    "a[aria-label*='Next' i], button[aria-label*='Next' i], "
                    "a:has-text('Next')"
                ).first
                try:
                    if next_link.count() == 0 or not next_link.is_enabled():
                        break
                    next_link.click(timeout=5_000)
                    page.wait_for_timeout(2_000)
                except Exception:
                    break
        finally:
            context.close()
            browser.close()

    return ingest_ebay_purchase_pages(pages_html, state)
