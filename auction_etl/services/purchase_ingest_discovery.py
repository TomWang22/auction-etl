"""Discover Buyee package invoices and eBay purchase rows for headed ingest.

Parsers are mechanical: HTML → package/order refs. Download and bill parsing
live elsewhere and reuse existing collection_import readers.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime
from html import unescape

BUYEE_PDFOUTPUT_TEMPLATE = (
    "https://buyee.jp/mybaggages/pdfoutput/{package_id}?lang=default"
)

_PACKAGE_ID_RE = re.compile(r"\bK\d{7,}\b")
_SHIPPED_RE = re.compile(
    r"Date\s*Shipped\s*[:：]?\s*([0-9]{4}[-/][0-9]{1,2}[-/][0-9]{1,2})",
    re.IGNORECASE,
)
_TRACKING_RE = re.compile(
    r"International\s+Shipping\s+Number\s*[:：]?\s*([A-Za-z0-9]+)",
    re.IGNORECASE,
)
_TAG_RE = re.compile(r"<[^>]+>")
_PDF_HREF_RE = re.compile(
    r"""(?:href|src)\s*=\s*["']([^"']*mybaggages/pdfoutput/(K\d{7,})[^"']*)["']""",
    re.IGNORECASE,
)
_ITEM_ROW_RE = re.compile(
    r"JDirectItems\s+Auction|1\s*item\(s\)",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class BuyeePackageRef:
    """One Buyee package that may have a shipping invoice PDF."""

    package_id: str
    shipped_on: date | None
    tracking_number: str | None
    item_count: int
    pdf_url: str
    billable: bool


def buyee_pdfoutput_url(package_id: str) -> str:
    """Return the canonical Buyee package invoice PDF URL."""

    cleaned = str(package_id or "").strip()
    if not cleaned:
        raise ValueError("package_id is required")
    return BUYEE_PDFOUTPUT_TEMPLATE.format(package_id=cleaned)


def _parse_day(raw: str | None) -> date | None:
    text = str(raw or "").strip().replace("/", "-")
    if not text:
        return None
    for fmt in ("%Y-%m-%d", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    try:
        parts = [int(part) for part in text.split("-")]
        if len(parts) == 3:
            return date(parts[0], parts[1], parts[2])
    except ValueError:
        return None
    return None


def _chunk_packages(html: str) -> list[tuple[str, str, str]]:
    """Split page text into (package_id, header, body) triples.

    A package id repeats inside its card (header, pdf link). Body runs from
    the first sighting of an id to the first sighting of the *next* distinct id.
    Header is the text immediately above that id (ship date / tracking).
    """

    text = unescape(html or "")
    matches = list(_PACKAGE_ID_RE.finditer(text))
    if not matches:
        return []

    first_pos: list[tuple[str, int]] = []
    seen: set[str] = set()
    for match in matches:
        package_id = match.group(0)
        if package_id in seen:
            continue
        seen.add(package_id)
        first_pos.append((package_id, match.start()))

    chunks: list[tuple[str, str, str]] = []
    header_lookback = 1_800
    for index, (package_id, start) in enumerate(first_pos):
        end = (
            first_pos[index + 1][1]
            if index + 1 < len(first_pos)
            else len(text)
        )
        # Date Shipped / tracking sit above the package number on live cards.
        # Bound the header by the previous package id so prior ship dates
        # cannot attach to the next card.
        if index == 0:
            header_start = max(0, start - header_lookback)
        else:
            header_start = first_pos[index - 1][1]
        header = text[header_start:start]
        body = text[start:end]
        chunks.append((package_id, header, body))
    return chunks


def _item_count_in_chunk(chunk: str) -> int:
    rows = _ITEM_ROW_RE.findall(chunk)
    # Count "1 item(s)" lines preferentially; fall back to auction labels.
    item_lines = re.findall(r"1\s*item\(s\)", chunk, flags=re.IGNORECASE)
    if item_lines:
        return len(item_lines)
    auction_labels = re.findall(r"JDirectItems\s+Auction", chunk, flags=re.IGNORECASE)
    return max(1, len(auction_labels)) if auction_labels else 0


def parse_buyee_mybaggages_html(html: str) -> tuple[BuyeePackageRef, ...]:
    """Read package cards from a Buyee Package Information / Delivery page."""

    text = unescape(html or "")
    pdf_by_id = {
        match.group(2): (
            match.group(1)
            if match.group(1).startswith("http")
            else f"https://buyee.jp{match.group(1)}"
        )
        for match in _PDF_HREF_RE.finditer(text)
    }

    packages: list[BuyeePackageRef] = []
    for package_id, header, body in _chunk_packages(text):
        # Live cards: Date Shipped / tracking above the package number.
        # Fixture cards: those labels sit in the body under the package number.
        plain_header = re.sub(r"\s+", " ", _TAG_RE.sub(" ", header))
        header_tail = plain_header[-400:] if plain_header else ""
        # Stop before the next card's Date Shipped header: that text sits
        # after this package's pdfoutput link on the live Delivery page.
        pdf_mark = re.search(
            rf"pdfoutput/{re.escape(package_id)}",
            body,
            flags=re.IGNORECASE,
        )
        body_region = body[: pdf_mark.end()] if pdf_mark else body
        plain_body = re.sub(r"\s+", " ", _TAG_RE.sub(" ", body_region))
        # Prefer body labels (fixture) then header labels (live Delivery).
        body_shipped = _SHIPPED_RE.search(plain_body)
        body_tracking = _TRACKING_RE.search(plain_body)
        shipped_match = body_shipped or _SHIPPED_RE.search(header_tail)
        tracking_match = body_tracking or _TRACKING_RE.search(header_tail)
        shipped_on = _parse_day(shipped_match.group(1) if shipped_match else None)
        tracking = tracking_match.group(1) if tracking_match else None
        item_count = _item_count_in_chunk(body_region)
        has_pdf = package_id in pdf_by_id
        # Delivery cards expose pdfoutput; in-storage/waiting cards do not.
        # Body ship/track covers the sample fixture (no pdf on waiting cards).
        billable = (
            has_pdf
            or body_shipped is not None
            or body_tracking is not None
        )
        packages.append(
            BuyeePackageRef(
                package_id=package_id,
                shipped_on=shipped_on,
                tracking_number=tracking,
                item_count=item_count,
                pdf_url=pdf_by_id.get(package_id) or buyee_pdfoutput_url(package_id),
                billable=billable,
            )
        )
    return tuple(packages)


def billable_buyee_packages(
    packages: tuple[BuyeePackageRef, ...] | list[BuyeePackageRef],
) -> tuple[BuyeePackageRef, ...]:
    """Return packages that look shipped enough to have an invoice PDF."""

    return tuple(pkg for pkg in packages if pkg.billable)
