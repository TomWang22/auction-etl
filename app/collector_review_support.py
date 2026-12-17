"""Pure helpers for Auction Collector Review."""

from __future__ import annotations

import json
import importlib
import math
import os
import re
from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

import pandas as pd

import auction_etl.services.discogs_identity as discogs_identity


NON_RECORD_MEDIA = frozenset(
    {
        "MAGAZINE",
        "PHOTO",
        "PHOTOBOOK",
        "PRINT",
        "STAMP",
        "USB",
        "DVD",
        "VHS",
        "LASERDISC",
        "SHEET_MUSIC",
        "TOY",
    }
)
MUSIC_RECORD_MEDIA = frozenset(
    {
        "LP",
        "LP_BOX_SET",
        "EP_7_INCH",
        "SINGLE_12_INCH",
        "12_INCH_SINGLE",
        "CD",
        "CD_BOX_SET",
        "CD_SINGLE_8CM",
        "SHM_CD",
        "SACD",
        "BLU_SPEC_CD",
        "CASSETTE",
        "CASSETTE_BOX_SET",
        "REEL_TO_REEL",
        "MIXED_MEDIA",
        "VINYL",
    }
)
SCENE_MAIN_RECORDS = "Main records"
SCENE_MAGAZINES = "Magazines"
SCENE_PRINTS = "Prints & photobooks"
PAPER_MEDIA = frozenset(
    {
        "PHOTO",
        "PRINT",
        "PHOTOBOOK",
        "STAMP",
        "MAGAZINE",
    }
)
SCENE_ALL = "All listings"
SCENE_OPTIONS = (
    SCENE_MAIN_RECORDS,
    SCENE_MAGAZINES,
    SCENE_PRINTS,
    SCENE_ALL,
)
MEDIA_GROUP_ALL_MUSIC = "All music"
MEDIA_GROUP_LP = "LP"
MEDIA_GROUP_CD = "CD"
MEDIA_GROUP_CASSETTE = "Cassette"
MEDIA_GROUP_SEVEN = '7"'
MEDIA_GROUP_TWELVE = '12"'
MEDIA_GROUP_LOTS = "Lots"
MEDIA_GROUP_MAGAZINES = "Magazines"
MEDIA_GROUP_EVERYTHING = "Everything"
MEDIA_GROUP_OPTIONS = (
    MEDIA_GROUP_ALL_MUSIC,
    MEDIA_GROUP_LP,
    MEDIA_GROUP_CD,
    MEDIA_GROUP_CASSETTE,
    MEDIA_GROUP_SEVEN,
    MEDIA_GROUP_LOTS,
    MEDIA_GROUP_MAGAZINES,
    MEDIA_GROUP_EVERYTHING,
)
MEDIA_GROUPS_SKIP_SCENE = frozenset(
    {
        MEDIA_GROUP_LOTS,
        MEDIA_GROUP_MAGAZINES,
        MEDIA_GROUP_EVERYTHING,
    }
)
LP_MEDIA = frozenset(
    {
        "LP",
        "LP_BOX_SET",
        "SINGLE_12_INCH",
        "12_INCH_SINGLE",
    }
)
CD_MEDIA = frozenset(
    {
        "CD",
        "CD_BOX_SET",
        "CD_SINGLE_8CM",
        "SHM_CD",
        "SACD",
        "BLU_SPEC_CD",
    }
)
CASSETTE_MEDIA = frozenset({"CASSETTE", "CASSETTE_BOX_SET"})
SEVEN_INCH_MEDIA = frozenset({"EP_7_INCH"})
TWELVE_INCH_MEDIA = frozenset({"SINGLE_12_INCH", "12_INCH_SINGLE"})
SOURCE_ORDER = (
    "Yahoo Auctions",
    "Yahoo フリマ",
    "eBay",
    "Gripsweat",
    "Buyee",
)
IDENTITY_ORDER = ("Filled", "Needs review", "Unmatched", "Lot")
MUSIC_IDENTITY_ORDER = ("Filled", "Needs review", "Unmatched")
IDENTITY_QUEUE_ALL = "All identities"
IDENTITY_QUEUE_OPTIONS = (IDENTITY_QUEUE_ALL, *IDENTITY_ORDER)
LOT_FORMAT_ALL = "All"
LOT_FORMAT_OPTIONS = (
    LOT_FORMAT_ALL,
    "LP",
    "Cassette",
    "CD",
    "EP",
    "Magazine",
    "Mixed",
)
BULK_LOT_MEDIA = {
    "LP_BULK_LOT": "LP bulk lot",
    "CD_BULK_LOT": "CD bulk lot",
    "EP_BULK_LOT": "EP bulk lot",
    "CASSETTE_BULK_LOT": "Cassette bulk lot",
    "MIXED_BULK_LOT": "Mixed bulk lot",
    "MAGAZINE_BULK_LOT": "Magazine bulk lot",
}
_LOT_FORMAT_MEDIA = {
    "LP": "LP_BULK_LOT",
    "CD": "CD_BULK_LOT",
    "EP": "EP_BULK_LOT",
    "Cassette": "CASSETTE_BULK_LOT",
    "Magazine": "MAGAZINE_BULK_LOT",
}

CATALOG_PATTERN = re.compile(
    r"""
    (?:
        [A-Z]{1,8}
        [\s._/-]*
        \d{2,8}
        (?:
            [\s._/-]+
            \d{1,5}
        )*
    )
    |
    (?:
        \d{6,12}
    )
    """,
    re.IGNORECASE | re.VERBOSE,
)


def review_media_slot(
    manual: Any,
    title: Any,
    stored: Any,
    *,
    title_hint: str | None = None,
) -> str:
    """Media chip for one listing.

    A saved choice stays on that chip. Otherwise use the title, then the
    stored fact, so an LP that was just filled in is under LP.
    Pass ``title_hint`` when the caller already classified the title so
    this does not run the classifier twice on the same row.
    """
    saved = clean_text(manual)
    if saved:
        display = saved
    else:
        hint_media = (
            title_hint
            if title_hint is not None
            else title_classification(title)[0]
        )
        display = hint_media or clean_text(stored) or ""
    if display.upper() == "VINYL":
        hint_media = (
            title_hint
            if title_hint is not None
            else title_classification(title)[0]
        )
        display = hint_media or ""
    if display in TWELVE_INCH_MEDIA:
        return "LP"
    return display


def bulk_lot_media(value: Any) -> bool:
    """True for a generic pile or one format of bulk lot."""
    text = clean_text(value)
    return text == "BULK_LOT" or text in BULK_LOT_MEDIA


def bulk_lot_choice(lot_format: Any) -> str:
    """The media-type value for a lot of this format."""
    return _LOT_FORMAT_MEDIA.get(clean_text(lot_format), "BULK_LOT")


_LOT_MIX_FORMATS = ("LP", "EP", "CD", "Cassette")
_LOT_MIX_LINE = re.compile(r"(?i)^Lot mix:\s*(.+)$")
_LOT_MIX_COUNT = re.compile(
    r"(?ix)"
    r"(?<![A-Za-z0-9])(?P<label>lps?|eps?|cds?|cassettes?|カセット)"
    r"\s*(?P<count>\d{1,3})(?!\d)\s*(?:枚|本)"
    r"|"
    r"(?<![A-Za-z0-9])(?P<count2>\d{1,3})(?!\d)\s*(?:枚|本)?\s*(?:x|×)?\s*"
    r"(?P<label2>lps|eps|cds|cassettes|カセット)(?![A-Za-z0-9])"
)
_LOT_MIX_NOTE_COUNT = re.compile(
    r"(?i)(?P<label>lps?|eps?|cds?|cassettes?)\s+(?P<count>\d{1,3})(?!\d)"
)


def _lot_mix_label(raw: str) -> str:
    token = clean_text(raw).casefold()
    if token in {"lp", "lps"}:
        return "LP"
    if token in {"ep", "eps"}:
        return "EP"
    if token in {"cd", "cds"}:
        return "CD"
    if token in {"cassette", "cassettes", "カセット"}:
        return "Cassette"
    return ""


def _lot_mix_counts(pattern: re.Pattern[str], text: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    for match in pattern.finditer(text):
        label = _lot_mix_label(match.group("label") or match.groupdict().get("label2") or "")
        count = safe_int(match.group("count") or match.groupdict().get("count2"))
        if not label or not count:
            continue
        counts[label] = counts.get(label, 0) + int(count)
    return {name: counts[name] for name in _LOT_MIX_FORMATS if name in counts}


def lot_mix_from_title(title: Any) -> dict[str, int]:
    """Counts named in the title, such as LP 2 枚 and EP 2 枚."""
    return _lot_mix_counts(_LOT_MIX_COUNT, clean_text(title))


def lot_mix_line(counts: dict[str, int] | None) -> str:
    """The notes line the mixed-lot counts own."""
    if not counts:
        return ""
    parts = [
        f"{name} {int(counts[name])}"
        for name in _LOT_MIX_FORMATS
        if int(counts.get(name) or 0) > 0
    ]
    if not parts:
        return ""
    return "Lot mix: " + ", ".join(parts) + "."


def lot_mix_from_notes(notes: Any) -> dict[str, int]:
    """Read the lot-mix line back into format counts."""
    for line in clean_text(notes).splitlines():
        match = _LOT_MIX_LINE.match(line.strip())
        if not match:
            continue
        return _lot_mix_counts(_LOT_MIX_NOTE_COUNT, match.group(1))
    return {}


def notes_without_lot_mix(notes: Any) -> str:
    """Notes box text. The mixed-lot counts own their line."""
    kept = [
        line
        for line in clean_text(notes).splitlines()
        if not _LOT_MIX_LINE.match(line.strip())
    ]
    return "\n".join(kept).strip()


def notes_with_lot_mix(notes: Any, counts: dict[str, int] | None) -> str:
    """Keep one lot-mix line. Other notes stay as written."""
    body = notes_without_lot_mix(notes)
    line = lot_mix_line(counts)
    if not line:
        return body
    if not body:
        return line
    return f"{line}\n{body}"


_TITLE_PIECE_COUNT = re.compile(
    r"(?<!\d)(\d{1,4})\s*(枚|点|冊|本|個|コ|巻)"
)
_TITLE_BARE_SET = re.compile(
    r"(?<!\d)(?<!万)(\d{1,4})\s*セット"
)
_TITLE_LOT_OF_PAREN = re.compile(
    r"\blot of\s+\w+\s+\((\d{1,4})\)",
    re.IGNORECASE,
)
_TITLE_LOT_PAREN = re.compile(
    r"\blot\s*\((\d{1,4})\)",
    re.IGNORECASE,
)
_TITLE_LOT_OF = re.compile(
    r"\blot of\s+\(?(\d{1,4})\b",
    re.IGNORECASE,
)
_TITLE_BUNDLE = re.compile(
    r"\bbundle\s+(\d{1,4})\b",
    re.IGNORECASE,
)
_TITLE_COUNT_TIMES_KIND = re.compile(
    r"(?<!\d)(\d{1,4})\s*x\s*(?:lot|cds?|lps?|eps?|cassettes?|records?|vinyl|singles?|discs?|magazines?)\b",
    re.IGNORECASE,
)
_TITLE_KIND_TIMES_COUNT = re.compile(
    r"\b(?:lot|cds?|lps?|eps?|cassettes?|records?|vinyl|singles?|discs?|magazines?)\s*x\s*(\d{1,4})\b",
    re.IGNORECASE,
)
_TITLE_SET_COUNT = re.compile(
    r"(?<!\d)(\d{1,4})\s*-\s*(?:disc|record|single)s?\s+set\b",
    re.IGNORECASE,
)
_TITLE_MEDIA_LOT = re.compile(
    r"(?<!\d\s)(?<!\d)(\d{1,4})\s+(?:cds?|lps?|eps?|cassettes?|magazines?)\s+lot\b",
    re.IGNORECASE,
)
_TITLE_VINYL_RECORDS = re.compile(
    r"(?<!\d)(\d{1,4})\s+vinyl records\b",
    re.IGNORECASE,
)
_TITLE_RECORDS = re.compile(
    r"(?<!best )(?<!\d)(\d{1,4})\s+records?\b",
    re.IGNORECASE,
)
_TITLE_MAGAZINE_GAP = re.compile(
    r"(?<!\d)(\d{1,4})(?!\d)\b(?:\s+\S+){0,6}\s+magazines?\b",
    re.IGNORECASE,
)
_TITLE_ENGLISH_PIECE = (
    _TITLE_LOT_OF_PAREN,
    _TITLE_LOT_PAREN,
    _TITLE_LOT_OF,
    _TITLE_BUNDLE,
    _TITLE_COUNT_TIMES_KIND,
    _TITLE_KIND_TIMES_COUNT,
    _TITLE_SET_COUNT,
    _TITLE_MEDIA_LOT,
    _TITLE_VINYL_RECORDS,
    _TITLE_RECORDS,
    _TITLE_MAGAZINE_GAP,
)
_AUCTION_CLOCK = ZoneInfo("Asia/Tokyo")


def title_piece_count(title: Any) -> int:
    """Pieces the title itself counts.

    Japanese piles add 枚, 点, 冊, 本, 個, コ, and 巻. 枚組, 本組, and
    巻組 are one factory set. An English pile uses the first clear count,
    such as “lot of 6”, “Lot(3)”, or “6-Disc Set”. A catalog fragment
    such as 4A is not a count. A title with no count stays 0 so the lot
    can be filled by hand.
    """
    text = clean_text(title)
    total = 0
    for match in _TITLE_PIECE_COUNT.finditer(text):
        follower = text[match.end(): match.end() + 1]
        if follower in {"組", "目"}:
            continue
        count = int(match.group(1))
        if count > 0:
            total += count
    if total == 0:
        for match in _TITLE_BARE_SET.finditer(text):
            count = int(match.group(1))
            if count > 0:
                total += count
    if total > 0:
        return total
    for pattern in _TITLE_ENGLISH_PIECE:
        for match in pattern.finditer(text):
            count = int(next(group for group in match.groups() if group))
            if pattern is _TITLE_MAGAZINE_GAP and 1900 <= count <= 2099:
                continue
            if count > 0:
                return count
    return 0


def auction_timeline_caption(
    opening: Any,
    closing: Any,
    marketplace: Any = None,
) -> str:
    """When this sale opened and closed, and how long that auction ran.

    Buyee clocks are Japan time, matching the auction page. A sale date
    with no clock stays a date. An opening that falls after the sale is
    the day we first saved the row, so it is not shown as the auction start.
    """
    opened = _clock_timestamp(opening)
    closed = _clock_timestamp(closing)
    buyee = clean_text(marketplace).casefold() == "buyee"
    zone = _AUCTION_CLOCK if buyee else timezone.utc
    zone_name = "JST" if buyee else "UTC"
    if opened is not None and closed is not None and opened <= closed:
        return (
            f"Opened {_format_auction_clock(opened, zone, zone_name)}"
            f" · Closed {_format_auction_clock(closed, zone, zone_name)}"
            f" · {_auction_ran(closed - opened)}"
        )
    if closed is not None:
        if _date_only_timestamp(closed):
            return f"Sold {_format_auction_date(closed)}"
        return f"Sold {_format_auction_clock(closed, zone, zone_name)}"
    return "Auction clock is not on this sale yet."


def _clock_timestamp(value: Any) -> datetime | None:
    timestamp = pd.to_datetime(value, errors="coerce", utc=True)
    if pd.isna(timestamp):
        return None
    return timestamp.to_pydatetime()


def _date_only_timestamp(value: datetime) -> bool:
    clock = value.astimezone(timezone.utc)
    return (
        clock.hour == 0
        and clock.minute == 0
        and clock.second == 0
        and clock.microsecond == 0
    )


def _format_auction_clock(
    value: datetime,
    zone: timezone | ZoneInfo,
    zone_name: str,
) -> str:
    local = value.astimezone(zone)
    if local.second:
        clock = local.strftime("%-d %b %Y %H:%M:%S")
    else:
        clock = local.strftime("%-d %b %Y %H:%M")
    return f"{clock} {zone_name}"


def _format_auction_date(value: datetime) -> str:
    return value.astimezone(timezone.utc).strftime("%-d %b %Y")


def _auction_ran(span: timedelta) -> str:
    total_seconds = int(span.total_seconds())
    if total_seconds < 0:
        total_seconds = 0
    days, remainder = divmod(total_seconds, 86400)
    hours, remainder = divmod(remainder, 3600)
    minutes, _seconds = divmod(remainder, 60)
    parts: list[str] = []
    if days:
        parts.append(f"{days} day" if days == 1 else f"{days} days")
    if hours:
        parts.append(f"{hours} hour" if hours == 1 else f"{hours} hours")
    if minutes and not days:
        parts.append(f"{minutes} minute" if minutes == 1 else f"{minutes} minutes")
    if not parts:
        parts.append("under a minute")
    return "Ran " + " ".join(parts)


def lot_count_noun(media: Any, lot_format: Any = None) -> str:
    """What to count in a pile. Only an LP lot is records."""
    kind = lot_format_name(media) or clean_text(lot_format)
    return {
        "LP": "Records",
        "CD": "CDs",
        "EP": "EPs",
        "Cassette": "Cassettes",
        "Magazine": "Magazines",
        "Mixed": "Pieces",
    }.get(kind, "Pieces")


def lot_format_name(media: Any) -> str:
    """LP, cassette, CD, EP, or magazine for a bulk lot. USB and VHS stay out."""
    text = clean_text(media)
    if text in BULK_LOT_MEDIA:
        label = BULK_LOT_MEDIA[text]
        if label == "Mixed bulk lot":
            return "Mixed"
        return label.replace(" bulk lot", "")
    slot = text.upper()
    if slot in LP_MEDIA or slot == "LP":
        return "LP"
    if slot in CD_MEDIA or slot == "CD":
        return "CD"
    if slot in CASSETTE_MEDIA or slot == "CASSETTE":
        return "Cassette"
    if slot in SEVEN_INCH_MEDIA or slot in {"EP", "EP_7_INCH"}:
        return "EP"
    if slot == "MAGAZINE":
        return "Magazine"
    return ""


def neighbor_listing_identity(
    identities: list[str],
    current: str,
) -> str | None:
    """The listing under this row. The one above, when this row is last."""
    return next_open_listing(identities, current, None)


def next_open_listing(
    identities: list[str],
    current: str,
    remaining: set[str] | None,
) -> str | None:
    """The next row still in this pile. Above, when nothing below is left."""
    ordered = [str(item) for item in identities]
    try:
        index = ordered.index(str(current))
    except ValueError:
        return None

    def still_open(item: str) -> bool:
        if item == str(current):
            return False
        if remaining is None:
            return True
        return item in remaining

    for item in ordered[index + 1 :]:
        if still_open(item):
            return item
    for item in reversed(ordered[:index]):
        if still_open(item):
            return item
    return None


def unchecked_review_identities(
    pile: list[str],
    frame: pd.DataFrame,
) -> set[str]:
    """Pile identities whose Status glyph is not ✓."""
    wanted = {str(item) for item in pile}
    if not wanted or frame is None or frame.empty:
        return set()
    if "marketplace" not in frame.columns or "listing_id" not in frame.columns:
        return set()
    glyph_col = (
        "recent_change_display"
        if "recent_change_display" in frame.columns
        else None
    )
    open_ids: set[str] = set()
    for _, row in frame.iterrows():
        identity = listing_identity(row.get("marketplace"), row.get("listing_id"))
        if identity not in wanted:
            continue
        glyph = clean_text(row.get(glyph_col)) if glyph_col else ""
        if glyph != "✓":
            open_ids.add(identity)
    return open_ids


def listing_stays_open(
    selected: str | None,
    *,
    in_filter: bool,
    in_sales: bool,
) -> bool:
    """Keep the editor open after Use this even when the pile no longer lists it."""
    if not selected:
        return False
    if in_filter:
        return True
    return in_sales


def review_lot_flag(title: Any, manual_bulk: Any) -> bool:
    """A saved lot choice wins. Otherwise the title, not a stale stored flag."""
    unset = is_missing(manual_bulk)
    if not unset:
        try:
            unset = bool(pd.isna(manual_bulk))
        except (TypeError, ValueError):
            unset = False
    _details, is_job_lot = _media_helpers()
    if unset:
        return bool(is_job_lot(clean_text(title)))
    return as_boolean(manual_bulk)


def listing_counts_as_lot(title: Any, manual_bulk: Any, media: Any) -> bool:
    """Whether this sale is one of the bulk-lot numbers.

    A saved format that is not a bulk-lot type leaves the lot count.
    With no format yet, the saved lot flag or the title decides.
    """
    chosen = clean_text(media)
    if chosen and chosen.casefold() != "automatic / unset":
        return bulk_lot_media(chosen)
    return review_lot_flag(title, manual_bulk)


def _frame_column(frame: pd.DataFrame, name: str) -> pd.Series:
    if name in frame.columns:
        return frame[name]
    return pd.Series([None] * len(frame), index=frame.index)


def _apply_lot_identity(frame: pd.DataFrame) -> pd.DataFrame:
    """The Lot mark and the lot count use the same rows."""
    if frame is None or frame.empty or "identity_status" not in frame.columns:
        return frame
    labels = {
        "filled_auto": "Filled",
        "filled_manual": "Filled",
        "needs_review": "Needs review",
        "unmatched": "Unmatched",
    }
    frame["identity_status_display"] = [
        labels.get(clean_text(value), clean_text(value) or "Unmatched")
        for value in frame["identity_status"]
    ]
    if "job_lot" in frame.columns:
        lots = frame["job_lot"].fillna(False).astype(bool)
        frame.loc[lots, "identity_status_display"] = "Lot"
    return frame


def place_review_media(frame: pd.DataFrame) -> pd.DataFrame:
    """Put each listing on the chip its format identifies, on every rerun."""
    if frame is None or frame.empty or "title" not in frame.columns:
        return frame
    # lot_format is only written here; surviving a filter/copy means chips
    # are already placed and a second title-classify pass is wasted.
    if (
        "lot_format" in frame.columns
        and "job_lot" in frame.columns
        and "media_display" in frame.columns
    ):
        return frame
    saved = _frame_column(frame, "collector_manual_media_type")
    shared = _frame_column(frame, "manual_media_type")
    stored = _frame_column(frame, "effective_media_type")
    auction_media = _frame_column(frame, "media_type")
    account_lots = _frame_column(frame, "collector_manual_bulk_lot")
    shared_lots = _frame_column(frame, "manual_bulk_lot")
    media_display: list[str] = []
    job_lots: list[bool] = []
    lot_formats: list[str] = []
    title_hint_cache: dict[str, str | None] = {}

    def _cached_title_hint(title: Any) -> str | None:
        text = clean_text(title)
        if text in title_hint_cache:
            return title_hint_cache[text]
        hint_media, _hint_catalog, _hint_lot = title_classification(text)
        title_hint_cache[text] = hint_media
        return hint_media

    for title, account_media, shared_media, effective, auction, account_lot, shared_lot in zip(
        frame["title"],
        saved,
        shared,
        stored,
        auction_media,
        account_lots,
        shared_lots,
        strict=True,
    ):
        chosen = clean_text(account_media) or clean_text(shared_media)
        fact = clean_text(effective) or clean_text(auction)
        bulk_flag = shared_lot if is_missing(account_lot) else account_lot
        # A saved non-lot format already names the chip — skip title regex.
        if chosen and chosen.casefold() != "automatic / unset":
            lot = bulk_lot_media(chosen)
            slot = review_media_slot(
                chosen,
                title,
                fact,
                title_hint="",
            )
            media_display.append(slot)
            job_lots.append(lot)
            if lot:
                mix = lot_mix_from_title(title)
                format_slot = review_media_slot(
                    None,
                    title,
                    fact,
                    title_hint=_cached_title_hint(title),
                )
                if len(mix) >= 2:
                    lot_formats.append("Mixed")
                else:
                    lot_formats.append(lot_format_name(format_slot))
            else:
                lot_formats.append("")
            continue
        titled_lot = review_lot_flag(title, bulk_flag)
        hint_media = _cached_title_hint(title)
        slot = review_media_slot(
            chosen,
            title,
            fact,
            title_hint=hint_media,
        )
        mix = lot_mix_from_title(title)
        format_slot = review_media_slot(
            None,
            title,
            fact,
            title_hint=hint_media,
        )
        if titled_lot and not chosen and len(mix) >= 2:
            slot = "MIXED_BULK_LOT"
        elif titled_lot and not chosen:
            slot = bulk_lot_choice(lot_format_name(format_slot))
        lot = listing_counts_as_lot(title, bulk_flag, chosen)
        media_display.append(slot)
        job_lots.append(lot)
        if lot and len(mix) >= 2:
            lot_formats.append("Mixed")
        else:
            lot_formats.append(lot_format_name(format_slot) if lot else "")
    placed = frame.copy()
    placed["media_display"] = media_display
    placed["job_lot"] = job_lots
    placed["lot_format"] = lot_formats
    if "catalog_display" in placed.columns:
        lots = placed["job_lot"].fillna(False).astype(bool)
        placed.loc[lots, "catalog_display"] = ""
    return _apply_lot_identity(placed)


def title_classification(
    title: Any,
) -> tuple[str | None, str | None, bool]:
    """Media, catalog, and bulk hints taken from the listing title.

    Classifier imports stay inside this function so Streamlit can load this
    module while ``app.collector_review`` is still executing as ``__main__``.
    """
    text = clean_text(title)
    if not text:
        return None, None, False

    catalog_token, _fold, _junk = _catalog_helpers()
    classify_media_details, _is_job_lot = _media_helpers()
    details = classify_media_details(text)
    return (
        details.format,
        catalog_token(title=text),
        details.bulk_lot,
    )


def media_matches_scene(
    media_display: Any,
    scene: str,
) -> bool:
    """True when a listing belongs on the selected collection scene."""
    media = clean_text(media_display).upper()
    if scene == SCENE_MAGAZINES:
        return media == "MAGAZINE"
    if scene == SCENE_PRINTS:
        return media in {"PHOTOBOOK", "PRINT", "PHOTO"}
    if scene == SCENE_ALL:
        return True
    if scene == SCENE_MAIN_RECORDS:
        if media in NON_RECORD_MEDIA:
            return False
        return media in MUSIC_RECORD_MEDIA or not media
    return True


def media_matches_group(
    media_display: Any,
    group: str,
    *,
    job_lot: bool = False,
) -> bool:
    """True when a listing belongs on the selected media chip."""
    media = clean_text(media_display).upper()
    if group == MEDIA_GROUP_EVERYTHING:
        return True
    if group == MEDIA_GROUP_LOTS:
        return bool(job_lot)
    if group == MEDIA_GROUP_MAGAZINES:
        return media == "MAGAZINE"
    if job_lot:
        return False
    if group == MEDIA_GROUP_ALL_MUSIC:
        if media in NON_RECORD_MEDIA:
            return False
        return media in MUSIC_RECORD_MEDIA or not media
    if group == MEDIA_GROUP_LP:
        return media in LP_MEDIA
    if group == MEDIA_GROUP_CD:
        return media in CD_MEDIA
    if group == MEDIA_GROUP_CASSETTE:
        return media in CASSETTE_MEDIA
    if group == MEDIA_GROUP_SEVEN:
        return media in SEVEN_INCH_MEDIA
    if group == MEDIA_GROUP_TWELVE:
        return media in LP_MEDIA
    return True


def format_count(value: int) -> str:
    """Customer-facing integer with thousands separators."""
    return f"{int(value):,}"


def identity_mix_caption(
    filled: int,
    needs_review: int,
    unmatched: int,
    lots: int = 0,
) -> str:
    """Readable match mix for the current view."""
    music_total = filled + needs_review + unmatched
    if music_total <= 0 and lots <= 0:
        return "No listings in this view."
    if music_total <= 0:
        return f"{format_count(lots)} bulk lots ready for review"
    parts = [
        f"{format_count(filled)} matched ({filled * 100 // music_total}%)",
        f"{format_count(needs_review)} need a decision ({needs_review * 100 // music_total}%)",
        f"{format_count(unmatched)} unmatched ({unmatched * 100 // music_total}%)",
    ]
    if lots:
        parts.append(f"{format_count(lots)} lots parked")
    return " · ".join(parts)


IDENTIFIED_FORMATS = LP_MEDIA | CD_MEDIA | CASSETTE_MEDIA | SEVEN_INCH_MEDIA


def release_identified_locally(
    *,
    catalog: Any,
    media: Any,
    title: Any = None,
    job_lot: bool = False,
) -> bool:
    """A pressing Discogs does not list is still filled when the copy is named.

    The needed facts are a real catalog number and a specific format.
    A bulk lot stays a lot. A title with no catalog stays unmatched.
    """
    if job_lot:
        return False
    if clean_text(media).upper() not in IDENTIFIED_FORMATS:
        return False
    catalog_text = clean_text(catalog)
    if not catalog_text:
        return False
    return not discogs_identity.is_junk_catalog(
        catalog_text,
        title=clean_text(title) or None,
    )


def apply_local_identity(frame: pd.DataFrame) -> pd.DataFrame:
    """Show Unmatched as Filled when the listing already names the pressing."""
    if frame is None or frame.empty or "identity_status_display" not in frame.columns:
        return frame
    catalogs = _frame_column(frame, "catalog_display")
    if catalogs.map(clean_text).eq("").all():
        catalogs = _frame_column(frame, "effective_catalog_number")
    medias = _frame_column(frame, "media_display")
    titles = _frame_column(frame, "title")
    lots = _frame_column(frame, "job_lot")
    updated: list[str] = []
    for status, catalog, media, title, lot in zip(
        frame["identity_status_display"],
        catalogs,
        medias,
        titles,
        lots,
        strict=True,
    ):
        label = clean_text(status) or "Unmatched"
        if label == "Unmatched" and clean_text(media).upper() in PAPER_MEDIA:
            label = "Not a record"
        elif label == "Unmatched" and release_identified_locally(
            catalog=catalog,
            media=media,
            title=title,
            job_lot=as_boolean(lot),
        ):
            label = "Filled"
        updated.append(label)
    placed = frame.copy()
    placed["identity_status_display"] = updated
    return placed


def identity_matches_queue(
    display: str,
    queue: str,
    *,
    job_lot: bool = False,
) -> bool:
    """True when a listing belongs on the selected Discogs work pile."""
    selected = (queue or IDENTITY_QUEUE_ALL).strip() or IDENTITY_QUEUE_ALL
    if selected == IDENTITY_QUEUE_ALL:
        return True
    if selected == "Lot":
        return bool(job_lot)
    if job_lot:
        return False
    return (display or "Unmatched") == selected


def rows_kept_after_search(
    filtered: pd.DataFrame,
    queue: pd.DataFrame,
    *,
    previous_identities: list[str],
    selected_identity: str | None,
    pinned: set[str],
    identity_queue: str,
) -> tuple[pd.DataFrame, set[str]]:
    """Keep a searched sale on Unmatched after Discogs marks it Needs review.

    The search writes needs_review. That is a different pile, so the row
    would leave the table before a cover is chosen. A row that was already
    on this table, or the one open now, stays until the pile changes.
    """
    if identity_queue != "Unmatched" or queue is None or queue.empty:
        return filtered, set()
    if "identity_status_display" not in queue.columns:
        return filtered, set()

    identities = [
        listing_identity(marketplace, listing_id)
        for marketplace, listing_id in zip(
            queue["marketplace"],
            queue["listing_id"],
            strict=False,
        )
    ]
    by_identity = dict(zip(identities, queue.index, strict=False))
    identity_by_label = dict(zip(queue.index, identities, strict=False))
    visible = {
        listing_identity(marketplace, listing_id)
        for marketplace, listing_id in zip(
            filtered["marketplace"],
            filtered["listing_id"],
            strict=False,
        )
    } if filtered is not None and not filtered.empty else set()
    candidates = set(pinned)
    candidates.update(str(item) for item in previous_identities)
    if selected_identity:
        candidates.add(str(selected_identity))
    selected_index = by_identity.get(str(selected_identity or ""))
    if (
        selected_index is not None
        and "identity_status_changed_at" in queue.columns
        and clean_text(queue.at[selected_index, "identity_status_display"])
        == "Needs review"
    ):
        opened_at = pd.to_datetime(
            queue.at[selected_index, "identity_status_changed_at"],
            utc=True,
            errors="coerce",
        )
        if pd.notna(opened_at):
            changed = pd.to_datetime(
                queue["identity_status_changed_at"],
                utc=True,
                errors="coerce",
            )
            same_search = (changed - opened_at).abs() <= pd.Timedelta(seconds=90)
            for index in queue.index[same_search.fillna(False).to_numpy()]:
                if clean_text(queue.at[index, "identity_status_display"]) == "Needs review":
                    candidates.add(identity_by_label[index])
    keep_index: list[Any] = []
    next_pins: set[str] = set()
    for identity in candidates:
        index = by_identity.get(identity)
        if index is None:
            continue
        status = clean_text(queue.at[index, "identity_status_display"])
        if status != "Needs review":
            continue
        next_pins.add(identity)
        if identity not in visible:
            keep_index.append(index)
    if not keep_index:
        return filtered, next_pins
    extra = queue.loc[keep_index]
    combined = (
        extra.copy()
        if filtered is None or filtered.empty
        else pd.concat([filtered, extra])
    )
    if {"closing_display", "listing_id"}.issubset(combined.columns):
        combined = combined.sort_values(
            by=["closing_display", "listing_id"],
            ascending=[False, True],
            na_position="last",
        )
    # Both frames are numbered from zero. A repeated number makes
    # later row lookups return two values at once.
    return combined.reset_index(drop=True), next_pins


def marketplace_source_label(marketplace: Any) -> str:
    """Stable Buyee / eBay / Gripsweat label for unique-sale charts."""
    value = clean_text(marketplace).casefold()
    if value == "buyee":
        return "Buyee"
    if value == "ebay":
        return "eBay"
    if value == "gripsweat":
        return "Gripsweat"
    if value in {"yahoo_auction", "yahoo-auctions", "yahoo"}:
        return "Yahoo Auctions"
    if value in {"yahoo_fleamarket", "yahoo_frima", "paypay_fleamarket"}:
        return "Yahoo フリマ"
    return clean_text(marketplace) or "Other"


def _latin_letter_share(text: str) -> float:
    letters = [character for character in text if character.isalpha()]
    if not letters:
        return 0.0
    return sum(1 for character in letters if ord(character) < 128) / len(letters)


def prefer_review_title(*candidates: Any) -> str:
    """Prefer the most Latin-script title (Discogs English when present)."""
    texts = [clean_text(item) for item in candidates if clean_text(item)]
    if not texts:
        return ""
    return max(texts, key=_latin_letter_share)


def _short_review_title(text: str, *, limit: int = 48) -> str:
    if len(text) <= limit:
        return text
    return f"{text[: max(0, limit - 1)]}…"


def review_save_timing_enabled() -> bool:
    """Opt-in RCA timing for Save → hop → Discogs (AUCTION_REVIEW_SAVE_TIMING=1)."""
    return os.environ.get("AUCTION_REVIEW_SAVE_TIMING", "").strip() in {
        "1",
        "true",
        "TRUE",
        "yes",
    }


def log_review_save_timing(event: str, **fields: Any) -> None:
    """Print one REVIEW_SAVE_TIMING line when timing is enabled."""
    if not review_save_timing_enabled():
        return
    parts = [f"REVIEW_SAVE_TIMING event={event}"]
    for key, value in fields.items():
        parts.append(f"{key}={value}")
    print(" ".join(parts), flush=True)


def collector_save_subject(
    *,
    marketplace: Any,
    media_type: Any = None,
    disc_count: Any = None,
    lot_mix: dict[str, int] | None = None,
    catalog: Any = None,
    matrix: Any = None,
    title: Any = None,
    album_title: Any = None,
    listing_id: Any = None,
    job_lot: bool = False,
    seller: Any = None,
) -> str:
    """Human label for save toasts: platform + album + catalog/matrix or lot.

    Listing ids confuse operators. Prefer ``Buyee, 17 cassette lot`` or
    ``eBay, Teresa Teng - 女記者, 27AH 1112`` (album + matrix/catalog).
    When known, append `` · sold by {seller}``.
    """

    def _with_seller(label: str) -> str:
        who = clean_text(seller)
        if not who:
            return label
        return f"{label} · sold by {who}"

    source = marketplace_source_label(marketplace)
    media = clean_text(media_type)
    mix = {
        clean_text(name): int(count)
        for name, count in (lot_mix or {}).items()
        if clean_text(name) and safe_int(count)
    }
    lot = bulk_lot_media(media) or (
        job_lot and media.casefold() in {"", "automatic / unset"}
    )
    if media == "MIXED_BULK_LOT" or (lot and mix):
        total = sum(mix.values()) if mix else (safe_int(disc_count) or 0)
        if mix:
            bits = []
            for name in ("LP", "EP", "CD", "Cassette"):
                count = mix.get(name) or 0
                if not count:
                    continue
                unit = {
                    "LP": "LP",
                    "EP": "EP",
                    "CD": "CD",
                    "Cassette": "cassette",
                }[name]
                bits.append(f"{count} {unit}")
            detail = " + ".join(bits) + " lot" if bits else "mixed lot"
            if total and not bits:
                detail = f"{total}-piece mixed lot"
            return _with_seller(f"{source}, {detail}")
        if total:
            return _with_seller(f"{source}, {total}-piece mixed lot")
        return _with_seller(f"{source}, mixed lot")
    if lot:
        count = safe_int(disc_count) or 0
        kind = lot_format_name(media) or "piece"
        if kind == "Cassette":
            unit = "cassette"
        elif kind == "Magazine":
            unit = "magazine"
        elif kind == "Mixed":
            return _with_seller(
                f"{source}, {count}-piece mixed lot"
                if count
                else f"{source}, mixed lot"
            )
        elif kind in {"LP", "EP", "CD"}:
            unit = kind
        else:
            unit = kind.lower() or "piece"
        if count:
            return _with_seller(f"{source}, {count} {unit} lot")
        return _with_seller(f"{source}, {unit} lot")
    matrix_text = clean_text(matrix)
    catalog_text = clean_text(catalog)
    identity = matrix_text or catalog_text
    # Pressing/Discogs title wins. Never prefer the raw marketplace listing title
    # when a matched album name is available (listing text is often Latin-heavy).
    album = clean_text(album_title) or clean_text(title)
    if identity and album:
        return _with_seller(
            f"{source} ({_short_review_title(album)}), {identity}"
        )
    if identity:
        return _with_seller(f"{source}, {identity}")
    if album:
        return _with_seller(
            f"{source} ({_short_review_title(album, limit=64)})"
        )
    listing = clean_text(listing_id)
    if listing:
        return _with_seller(f"{source}, {listing}")
    return _with_seller(source)


def drop_overlapping_gripsweat_rows(
    dataframe: pd.DataFrame,
) -> pd.DataFrame:
    """Keep eBay as the visible row when Gripsweat archived the same listing."""
    if dataframe.empty:
        return dataframe.copy()

    frame = dataframe.copy()
    marketplace = (
        frame["marketplace"]
        .map(clean_text)
        .str.casefold()
    )
    listing_id = frame["listing_id"].map(clean_text)
    ebay_ids = set(listing_id[marketplace == "ebay"])
    overlap = (marketplace == "gripsweat") & listing_id.isin(ebay_ids)
    return frame.loc[~overlap].copy()


def drop_overlapping_buyee_for_yahoo_rows(
    dataframe: pd.DataFrame,
) -> pd.DataFrame:
    """Keep Yahoo Auctions when Buyee proxied the same Yahoo auction id."""
    if dataframe.empty:
        return dataframe.copy()

    frame = dataframe.copy()
    marketplace = (
        frame["marketplace"]
        .map(clean_text)
        .str.casefold()
    )
    listing_id = frame["listing_id"].map(clean_text)
    yahoo_ids = set(listing_id[marketplace == "yahoo_auction"])
    overlap = (marketplace == "buyee") & listing_id.isin(yahoo_ids)
    return frame.loc[~overlap].copy()


def drop_overlapping_yahoo_fleamarket_for_auction_rows(
    dataframe: pd.DataFrame,
) -> pd.DataFrame:
    """Keep Yahoo Auctions when フリマ repeats the same listing id.

    PayPay sold search can resurface Yahoo Auction ids with the same
    title/price/close time. Count that hammer once (auction wins).
    """
    if dataframe.empty:
        return dataframe.copy()

    frame = dataframe.copy()
    marketplace = (
        frame["marketplace"]
        .map(clean_text)
        .str.casefold()
    )
    listing_id = frame["listing_id"].map(clean_text)
    auction_ids = set(listing_id[marketplace == "yahoo_auction"])
    overlap = (
        marketplace == "yahoo_fleamarket"
    ) & listing_id.isin(auction_ids)
    return frame.loc[~overlap].copy()


def shortlist_preview_thumb(raw: Any) -> str:
    """First Discogs search-hit thumb so Review can compare sleeves."""
    for hit in _shortlist_rows(raw):
        thumb = clean_text(hit.get("thumb") or hit.get("cover_image"))
        if thumb:
            return thumb
    return ""


def shortlist_preview_label(raw: Any) -> str:
    """First Discogs search-hit label for unlabeled review rows."""
    hits = _shortlist_rows(raw)
    if not hits:
        return ""
    labels = hits[0].get("label") or []
    if isinstance(labels, str):
        return clean_text(labels)
    if isinstance(labels, list) and labels:
        return clean_text(labels[0])
    return ""


def _shortlist_rows(raw: Any) -> list[dict[str, Any]]:
    payload = raw
    if isinstance(payload, str):
        text = payload.strip()
        if not text:
            return []
        try:
            payload = json.loads(text)
        except ValueError:
            return []
    if not isinstance(payload, list):
        return []
    return [row for row in payload if isinstance(row, dict)]


def is_missing(value: Any) -> bool:
    """Return whether a scalar value represents missing data."""
    if value is None:
        return True

    if isinstance(value, str):
        return value.strip().lower() in {
            "",
            "nan",
            "nat",
            "none",
            "null",
            "<na>",
        }

    if isinstance(value, float):
        return math.isnan(value)

    return False


def clean_text(value: Any) -> str:
    """Return normalized display text."""
    if is_missing(value):
        return ""

    return str(value).strip()


def safe_float(value: Any) -> float | None:
    """Convert a scalar value to float when possible."""
    if is_missing(value):
        return None

    try:
        result = float(value)
    except (TypeError, ValueError):
        return None

    if math.isnan(result):
        return None

    return result


def safe_int(value: Any) -> int | None:
    """Convert a scalar value to int when possible."""
    number = safe_float(value)

    if number is None:
        return None

    return int(number)


def patch_release_year(value: Any) -> int | None:
    """Discogs cards often send year as '1980'; warehouse year is numeric."""
    if value in (None, ""):
        return None
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def coerce_review_patch_value(column: pd.Series, value: Any) -> Any:
    """Match a session patch to the frame column dtype so .at cannot crash."""
    if value is None:
        return pd.NA
    dtype = column.dtype
    if pd.api.types.is_bool_dtype(dtype):
        if isinstance(value, str) and clean_text(value).casefold() in {
            "",
            "nan",
            "none",
            "null",
        }:
            return pd.NA
        return bool(as_boolean(value))
    if pd.api.types.is_integer_dtype(dtype):
        number = safe_int(value)
        return pd.NA if number is None else int(number)
    if pd.api.types.is_float_dtype(dtype):
        if value in ("",):
            return pd.NA
        try:
            return float(value)
        except (TypeError, ValueError):
            return pd.NA
    if pd.api.types.is_datetime64_any_dtype(dtype):
        stamp = pd.to_datetime(value, utc=True, errors="coerce")
        return stamp if not pd.isna(stamp) else pd.NaT
    return value


_MEDIA_FORM_ALIASES = {
    "SHM_CD": "CD",
    "SACD": "CD",
    "BLU_SPEC_CD": "CD",
    "7_INCH": "EP_7_INCH",
    "12_INCH_SINGLE": "SINGLE_12_INCH",
}


def _row_value(row: Any, name: str) -> Any:
    """Read a review column, including the collector_ alias."""
    for candidate in (name, f"collector_{name}"):
        if isinstance(row, pd.Series) and candidate not in row.index:
            continue
        try:
            value = row.get(candidate) if hasattr(row, "get") else row[candidate]
        except (KeyError, TypeError, AttributeError):
            continue
        if not is_missing(value):
            return value
    return None


def _option_choice(value: Any, options: tuple[str, ...]) -> str | None:
    """Map a stored fact onto a form option, skipping generic Vinyl."""
    text = clean_text(value)
    if not text or text == "Automatic / unset":
        return None
    mapped = _MEDIA_FORM_ALIASES.get(text.upper(), text)
    if mapped in options:
        return mapped
    return None


def condition_profile(media: str | None) -> dict[str, str]:
    """Grade labels for the format on the open form.

    A bulk lot is not one sleeve. A CD, a cassette, an LP, and a 7"
    each name their own parts so the same two dropdowns stay obvious.
    """
    shown = clean_text(media)
    letter_help = (
        "S through D is the shop scale: S sealed, A clean, "
        "B generally good, C a little worn, D heavily worn. "
        "Goldmine is M, NM, VG, G, F, and P. "
        "Use the scale this seller used."
    )
    if bulk_lot_media(shown):
        paper_lot = lot_format_name(shown) == "Magazine"
        return {
            "kind": "lot",
            "scale": "both" if paper_lot else "vinyl",
            "media_label": "Lot condition",
            "cover_label": "",
            "help": (
                "One grade for the whole pile of magazines."
                if paper_lot
                else (
                    "One grade for the whole pile. "
                    "These records are not one sleeve and one disc."
                )
            ),
            "caption": (
                "Several magazines in one sale. There is no single issue grade."
                if paper_lot
                else (
                    "Several records in one sale. "
                    "There is no single catalog, obi, or sleeve grade."
                )
            ),
            "insert_label": "Insert",
            "show_obi": "no",
            "show_poster": "no",
            "poster_label": "",
        }
    if shown in CD_MEDIA:
        return {
            "kind": "cd",
            "scale": "both",
            "media_label": "Disc",
            "cover_label": "Jewel case",
            "help": letter_help,
            "caption": (
                "A CD is a disc and a jewel case. The booklet is the insert. "
                "Sellers grade it on the shop scale or on Goldmine."
            ),
            "insert_label": "Booklet",
            "show_obi": "yes",
            "show_poster": "no",
            "poster_label": "",
        }
    if _is_cassette(shown):
        return {
            "kind": "cassette",
            "scale": "both",
            "media_label": "Tape",
            "cover_label": "Shell",
            "help": letter_help,
            "caption": (
                "A cassette is a tape and a shell. "
                "It includes a lyric card, not an obi or a poster. "
                "Sellers grade it on the shop scale or on Goldmine."
            ),
            "insert_label": "Lyric card",
            "show_obi": "no",
            "show_poster": "no",
            "poster_label": "",
        }
    if shown in PAPER_MEDIA:
        names = {
            "PHOTO": "photo",
            "PRINT": "print",
            "PHOTOBOOK": "photobook",
            "STAMP": "stamp",
            "MAGAZINE": "magazine",
        }
        piece = names.get(shown, "piece")
        return {
            "kind": "paper",
            "scale": "both",
            "media_label": "Condition",
            "cover_label": "",
            "help": "One grade for this piece. It is not a record.",
            "caption": f"A {piece} is not a record. One condition is enough.",
            "insert_label": "Insert",
            "show_obi": "no",
            "show_poster": "no",
            "poster_label": "",
        }
    if shown in {"DVD", "LASERDISC"}:
        video = "DVD" if shown == "DVD" else "laserdisc"
        return {
            "kind": "video",
            "scale": "both",
            "media_label": "Disc",
            "cover_label": "Case" if shown == "DVD" else "Jacket",
            "help": letter_help,
            "caption": (
                f"A {video} is a disc and a "
                f"{'case' if shown == 'DVD' else 'jacket'}. "
                "Sellers grade it on the shop scale or on Goldmine."
            ),
            "insert_label": "Insert",
            "show_obi": "yes",
            "show_poster": "no",
            "poster_label": "",
        }
    if shown == "EP_7_INCH":
        return {
            "kind": "ep",
            "scale": "vinyl",
            "media_label": "Record",
            "cover_label": "Sleeve",
            "help": "",
            "caption": 'A 7" is a record and a sleeve. Obi is only on a Japanese pressing.',
            "insert_label": "Insert",
            "show_obi": "yes",
            "show_poster": "no",
            "poster_label": "",
        }
    if shown in {"LP", "SINGLE_12_INCH", "LP_BOX_SET"}:
        return {
            "kind": "lp",
            "scale": "vinyl",
            "media_label": "Record",
            "cover_label": "Jacket",
            "help": "",
            "caption": (
                "A Japanese LP can have an obi. "
                "An LP can have an insert and a poster together. "
                "A pressing from outside Japan has no obi. "
                "A sealed copy can still be insert only, pin-up in the insert, "
                "or factory no insert."
            ),
            "insert_label": "Insert",
            "show_obi": "yes",
            "show_poster": "yes",
            "poster_label": "Poster / pin-up",
        }
    return {
        "kind": "other",
        "scale": "vinyl",
        "media_label": "Media condition",
        "cover_label": "Cover condition",
        "help": "",
        "caption": "",
        "insert_label": "Insert / lyric sheet",
        "show_obi": "yes",
        "show_poster": "yes",
        "poster_label": "Poster",
    }


_SHOP_GRADES = ("S", "A", "B", "C", "D")
_GOLDMINE_GRADES = (
    "M",
    "NM",
    "EX+",
    "EX",
    "EX-",
    "E+",
    "E",
    "E-",
    "VG++",
    "VG+",
    "VG",
    "G+",
    "G",
    "F",
    "P",
)


def condition_grade_options(scale: str) -> tuple[str, ...]:
    """Shop letters, Goldmine, or both. A cassette seller may use either."""
    if scale == "letter":
        grades = _SHOP_GRADES
    elif scale == "both":
        grades = _SHOP_GRADES + _GOLDMINE_GRADES
    else:
        grades = _GOLDMINE_GRADES
    return ("Automatic / unset",) + grades


SEALED_GRADE = "S"
_SEALED_GRADES = frozenset({SEALED_GRADE, "M"})


def sealed_allowed_for_grades(
    media: object,
    cover: object,
    *,
    require_cover: bool = True,
) -> bool:
    """Sealed only when grades are mint: S or M (both sides when a cover/case exists)."""

    media_grade = str(media or "").strip()
    if media_grade not in _SEALED_GRADES:
        return False
    if not require_cover:
        return True
    return str(cover or "").strip() in _SEALED_GRADES


def sealed_choice_for_grades(
    media: object,
    cover: object,
    sealed: object,
    *,
    require_cover: bool = True,
) -> str:
    """M/S on both sides instantly means Sealed=Yes; any set non-mint grade means No."""

    if sealed_allowed_for_grades(
        media,
        cover,
        require_cover=require_cover,
    ):
        return "Yes"
    media_grade = str(media or "").strip()
    cover_grade = str(cover or "").strip()
    media_set = bool(media_grade) and media_grade != "Automatic / unset"
    cover_set = bool(cover_grade) and cover_grade != "Automatic / unset"
    if media_set or cover_set:
        return "No"
    choice = str(sealed or "").strip() or "Automatic / unset"
    return choice


def grades_when_sealed(options: tuple[str, ...]) -> tuple[str, ...]:
    """S means sealed. A Goldmine list does not already include that letter."""
    if SEALED_GRADE in options:
        return options
    if options and options[0] == "Automatic / unset":
        return (options[0], SEALED_GRADE, *options[1:])
    return (SEALED_GRADE, *options)


PINUP_INSERT_NOTE = "Pin-up is the insert."
INSERT_ONLY_NOTE = "Insert only."
MISSING_INSERT_ONLY = "Missing insert only"
MISSING_INSERT_ONLY_NOTE = "Missing insert only."
FACTORY_NO_INSERT_NOTE = "Factory no insert."
MISSING_INSERT = "Missing the insert"
FACTORY_NO_OBI = "Factory no obi"
MISSING_OBI = "Missing the obi"
FACTORY_NO_POSTER = "Factory no poster"
MISSING_POSTER = "Missing the poster"
MISSING_POSTER_ONLY = "Missing poster only"
MISSING_POSTER_ONLY_NOTE = "Missing poster only."
_INSERT_FACT_NOTES = (
    PINUP_INSERT_NOTE,
    INSERT_ONLY_NOTE,
    MISSING_INSERT_ONLY_NOTE,
    FACTORY_NO_INSERT_NOTE,
)
_OBI_FACT_NOTES = (
    "Factory no obi.",
    "Missing the obi.",
)
_POSTER_FACT_NOTES = (
    "Poster only.",
    MISSING_POSTER_ONLY_NOTE,
    "Pin-up is the poster.",
    "Factory no poster.",
    "Missing the poster.",
)
LP_INSERT_OPTIONS = (
    "Automatic / unset",
    "Yes",
    MISSING_INSERT,
    "Insert only",
    MISSING_INSERT_ONLY,
    "Pin-up is the insert",
    "Factory no insert",
)
LP_OBI_OPTIONS = (
    "Automatic / unset",
    "Yes",
    MISSING_OBI,
    FACTORY_NO_OBI,
)
LP_POSTER_OPTIONS = (
    "Automatic / unset",
    "Yes",
    MISSING_POSTER,
    "Poster only",
    MISSING_POSTER_ONLY,
    "Pin-up is the poster",
    FACTORY_NO_POSTER,
)


def notes_insert_fact(notes: Any) -> str:
    """The LP paper fact stored for this copy, if the form recorded one."""
    text = clean_text(notes)
    for line in text.splitlines():
        if line.strip() in _INSERT_FACT_NOTES:
            return line.strip()
    return ""


def notes_without_insert_fact(notes: Any) -> str:
    """Notes box text. The insert control owns the factory-paper line."""
    text = clean_text(notes)
    kept = [
        line
        for line in text.splitlines()
        if line.strip() not in _INSERT_FACT_NOTES
    ]
    return "\n".join(kept).strip()


def notes_with_insert_fact(notes: Any, fact: str | None) -> str:
    """Keep one paper fact. The other two come off so they cannot stack."""
    body = notes_without_insert_fact(notes)
    if not fact:
        return body
    if not body:
        return fact
    return f"{fact}\n{body}"


def insert_owns_poster(insert: str) -> bool:
    """Insert-only packs never included a separate poster or pin-up.

    Plain Missing the insert leaves poster alone. Missing insert only is
    still an insert-only pack — poster stays out. Factory no insert is
    handled by ``factory_no_insert_implies_no_poster``.
    """
    return insert in {
        "Pin-up is the insert",
        "Insert only",
        MISSING_INSERT_ONLY,
    }


def poster_owns_insert(poster: str) -> bool:
    """Poster / pin-up is the only factory paper — no separate insert."""
    return poster in {"Poster only", "Pin-up is the poster", MISSING_POSTER_ONLY}


def factory_no_insert_implies_no_poster(insert: str, poster: str) -> bool:
    """Factory no insert also means factory no poster.

    Exception: poster-only / pin-up is the poster / missing poster only —
    those packs never had an insert, so insert stays factory-no while
    poster keeps its explicit fact.
    """
    return insert == "Factory no insert" and not poster_owns_insert(poster)


PINUP_POSTER_NOTE = "Pin-up is the poster."
POSTER_ONLY_NOTE = "Poster only."
FACTORY_NO_POSTER_NOTE = "Factory no poster."
MISSING_POSTER_NOTE = "Missing the poster."


def notes_poster_fact(notes: Any) -> str:
    """The LP poster/pin-up fact stored for this copy, if recorded."""
    text = clean_text(notes)
    for line in text.splitlines():
        if line.strip() in _POSTER_FACT_NOTES:
            return line.strip()
    return ""


def notes_without_poster_fact(notes: Any) -> str:
    """Notes box text without the poster/pin-up lines the poster control owns."""
    text = clean_text(notes)
    kept = [
        line
        for line in text.splitlines()
        if line.strip() not in _POSTER_FACT_NOTES
    ]
    return "\n".join(kept).strip()


def notes_without_pack_facts(notes: Any) -> str:
    """Free-text notes only — dropdowns own the insert/poster pack lines."""
    return notes_without_poster_fact(notes_without_insert_fact(notes))


def notes_with_poster_fact(notes: Any, fact: str | None) -> str:
    """Keep one poster fact. Other poster facts come off so they cannot stack."""
    body = notes_without_poster_fact(notes)
    if not fact:
        return body
    if not body:
        return fact
    return f"{fact}\n{body}"


def edition_values_from_form(
    *,
    insert: str,
    poster: str,
    notes: str = "",
) -> dict[str, Any]:
    """Persist insert/poster the way Review Save does for this copy's pack.

    Factory no insert also means factory no poster, unless poster is
    explicitly poster-only / pin-up is the poster / missing poster only.
    Missing the insert means the pressing included an insert (poster still
    independent). Missing insert only means the pressing was insert-only
    and this copy lacks that sheet — poster stays Factory no poster. Poster
    only / Missing poster only mirror that for poster-only packs.
    """

    poster_only = poster_owns_insert(poster)
    insert_only_pack = insert_owns_poster(insert)
    force_no_poster = (
        insert_only_pack
        or factory_no_insert_implies_no_poster(insert, poster)
        or poster == FACTORY_NO_POSTER
    )
    insert_fact = {
        "Pin-up is the insert": PINUP_INSERT_NOTE,
        "Insert only": INSERT_ONLY_NOTE,
        MISSING_INSERT_ONLY: MISSING_INSERT_ONLY_NOTE,
        "Factory no insert": FACTORY_NO_INSERT_NOTE,
    }.get(insert)
    if poster_only:
        insert_fact = FACTORY_NO_INSERT_NOTE

    if poster_only:
        insert_present: bool | None = False
    elif insert in {"Yes", "Insert only", "Pin-up is the insert"}:
        insert_present = True
    elif insert in {MISSING_INSERT, MISSING_INSERT_ONLY, "No", "Factory no insert"}:
        insert_present = False
    else:
        insert_present = None

    if (insert_only_pack or factory_no_insert_implies_no_poster(insert, poster)) and not poster_only:
        poster_present: bool | None = False
    elif poster in {"Yes", "Pin-up is the poster", "Poster only"}:
        poster_present = True
    elif poster in {"No", MISSING_POSTER, MISSING_POSTER_ONLY, FACTORY_NO_POSTER}:
        poster_present = False
    else:
        poster_present = None

    body = notes_without_pack_facts(notes)
    if poster_only:
        if poster == MISSING_POSTER_ONLY:
            poster_fact = MISSING_POSTER_ONLY_NOTE
        elif poster == "Poster only":
            poster_fact = POSTER_ONLY_NOTE
        else:
            poster_fact = PINUP_POSTER_NOTE
        packed = f"{FACTORY_NO_INSERT_NOTE}\n{poster_fact}"
    else:
        poster_fact = None
        if force_no_poster:
            poster_fact = FACTORY_NO_POSTER_NOTE
        elif poster == MISSING_POSTER:
            poster_fact = MISSING_POSTER_NOTE
        parts = [part for part in (insert_fact, poster_fact) if part]
        packed = "\n".join(parts)
    if packed and body:
        stored_notes = f"{packed}\n{body}"
    else:
        stored_notes = packed or body
    return {
        "manual_insert_present": insert_present,
        "manual_poster_present": poster_present,
        "manual_completeness_notes": stored_notes or None,
    }


def notes_pinup_is_insert(notes: Any) -> bool:
    """True when this copy's pin-up is the insert, not a separate poster."""
    return notes_insert_fact(notes) == PINUP_INSERT_NOTE


def notes_without_pinup(notes: Any) -> str:
    """Notes box text, without the pin-up line the poster control owns."""
    return notes_without_insert_fact(notes)


def notes_with_pinup(notes: Any, include: bool) -> str:
    """Keep or drop the pin-up line. Other notes stay as the user wrote them."""
    return notes_with_insert_fact(notes, PINUP_INSERT_NOTE if include else None)


def _pack_names(names: list[str]) -> str:
    if len(names) == 1:
        return names[0]
    if len(names) == 2:
        return f"{names[0]} and {names[1]}"
    return ", ".join(names[:-1]) + ", and " + names[-1]


def factory_pack_sentence(obi: str, insert: str, poster: str) -> str:
    """What this LP came with from the factory, and what complete means.

    Sleeve and record are always part of the copy. The paper pack can be an
    obi, an insert, and a poster together. A pressing from outside Japan has
    no obi, and it is complete when the insert and the poster are both here.
    Insert only, a pin-up that is the insert, and factory no insert are the
    other packs. Missing the insert means the pressing included one and this
    copy does not have it.
    """
    obi_yes = obi == "Yes"
    obi_no = obi in {"No", MISSING_OBI, FACTORY_NO_OBI}
    poster_yes = poster in {"Yes", "Poster only", "Pin-up is the poster"}
    poster_no = poster in {
        "No",
        MISSING_POSTER,
        MISSING_POSTER_ONLY,
        FACTORY_NO_POSTER,
    }
    poster_name = "the poster" if poster in {"Yes", "Poster only"} else "the pin-up"
    with_copy = "with the sleeve and the record"

    if insert == "Insert only":
        # The insert is the only extra paper. Poster and pin-up are No.
        # Obi is separate: a Japanese copy can still have the strip.
        if obi_yes:
            return (
                "This pressing came with an obi and the insert. "
                "The insert is the only extra paper. "
                f"Complete means the obi and that sheet are here, {with_copy}. "
                "There is no poster and no pin-up."
            )
        if obi_no:
            return (
                "This pressing came with the insert only. "
                f"Complete means that sheet is here, {with_copy}. "
                "There is no obi, no poster, and no pin-up."
            )
        return (
            "This pressing came with the insert only. "
            f"Complete means that sheet is here, {with_copy}. "
            "There is no poster and no pin-up. "
            "Set obi if this copy has the Japanese strip."
        )
    if insert == MISSING_INSERT_ONLY:
        return (
            "This pressing came with the insert only — no poster and no pin-up. "
            "This copy is missing that sheet, so it is not complete. "
            "Poster is not involved."
        )
    if insert == "Pin-up is the insert":
        if obi_yes:
            return (
                "This pressing came with an obi and a pin-up that is the insert. "
                f"Complete means both are here, {with_copy}. "
                "There is no separate poster."
            )
        if obi_no:
            return (
                "This pressing came with a pin-up that is the insert. "
                f"Complete means that sheet is here, {with_copy}. "
                "There is no obi and no separate poster."
            )
        return (
            "This pressing came with a pin-up that is the insert. "
            f"Complete means that sheet is here, {with_copy}. "
            "Set obi if this copy has the Japanese strip. "
            "There is no separate poster."
        )
    if insert == "Factory no insert":
        came: list[str] = []
        needed: list[str] = []
        if obi_yes:
            came.append("an obi")
            needed.append("the obi")
        if poster_yes:
            came.append("a poster" if poster == "Yes" else "a pin-up")
            needed.append(poster_name)
        if came:
            verb = "is" if len(came) == 1 else "are"
            return (
                "This pressing never included an insert. "
                f"It came with {_pack_names(came)}. "
                f"Complete means {_pack_names(needed)} {verb} here, {with_copy}."
            )
        if poster_no:
            return (
                "This pressing never included an insert. "
                "Complete means the sleeve and the record. "
                "There is no obi and no pin-up."
                if obi_no
                else "This pressing never included an insert. "
                "Complete means the sleeve and the record. "
                "There is no pin-up. "
                "Set obi if this copy has the Japanese strip."
            )
        return (
            "This pressing never included an insert. "
            "Complete does not require one. "
            "There is no pin-up. "
            "Set obi if this copy has the Japanese strip."
        )
    if insert == "Yes":
        included = []
        if obi_yes:
            included.append("the obi")
        included.append("the insert")
        if poster_yes:
            included.append(poster_name)
        absent: list[str] = []
        if obi_no:
            absent.append("no obi")
        if poster_no:
            absent.append("no pin-up")
        if len(included) == 1:
            lead = f"Complete means the insert is here, {with_copy}."
        else:
            lead = (
                f"Complete means {_pack_names(included)} are here, {with_copy}."
            )
        if absent:
            return lead + " This pressing has " + " and ".join(absent) + "."
        unset: list[str] = []
        if not obi_yes and not obi_no:
            unset.append("obi")
        if not poster_yes and not poster_no:
            unset.append("the poster")
        if unset:
            pronoun = "it" if len(unset) == 1 else "them"
            return (
                lead
                + f" Set {_pack_names(unset)} if this pressing came with {pronoun}."
            )
        came_with = "a poster" if poster == "Yes" else "a pin-up"
        return (
            f"This pressing came with an obi, an insert, and {came_with}. " + lead
        )
    if insert in {MISSING_INSERT, "No"}:
        still = ""
        if obi_yes and poster_yes:
            still = " The obi and the pin-up can still be on this copy."
        elif obi_yes and poster_no:
            still = " The obi can still be on this copy. There is no pin-up."
        elif obi_no and poster_yes:
            still = " There is no obi. The pin-up can still be on this copy."
        elif obi_no and poster_no:
            still = " There is no obi and no pin-up."
        return (
            "This copy is missing the insert. The pressing included one, "
            "so this copy is not complete."
            + still
            + " Missing the insert does not change the poster answer. "
            + "Insert only means that sheet is here, with no poster and no pin-up. "
            + "Factory no insert means the pressing never included one."
        )
    return (
        "Complete is whatever this pressing came with. "
        "That can be an obi, an insert, and a pin-up. "
        "It can be an obi and an insert. "
        "It can be the insert only. "
        "It can be a pin-up that is the insert. "
        "It can be poster only / a pin-up that is the poster. "
        "It can be factory no insert. "
        "Missing the insert leaves poster alone; missing the poster leaves insert alone."
    )


def review_media_from_discogs(
    formats: Any = None,
    *,
    media_type: Any = None,
) -> str | None:
    """Map Discogs format / pressing media onto Review media codes (CD, LP, …).

    Matching is format-aware, not catalog-only — Use this must paint this into
    the top Media type control.
    """
    stored = clean_text(media_type).upper().replace(" ", "_").replace("-", "_")
    aliases = {
        "SHM_CD": "CD",
        "SACD": "CD",
        "BLU_SPEC_CD": "CD",
        "VINYL": "LP",
        "7_INCH": "EP_7_INCH",
        "EP": "EP_7_INCH",
        "12_INCH": "SINGLE_12_INCH",
        "12_INCH_SINGLE": "SINGLE_12_INCH",
        "LASERDISC": "DVD",
        "LP_BOX_SET": "LP",
        "CASSETTE_BOX_SET": "CASSETTE",
    }
    if stored in aliases:
        return aliases[stored]
    if stored in {
        "LP",
        "EP_7_INCH",
        "SINGLE_12_INCH",
        "CD",
        "CD_BOX_SET",
        "CASSETTE",
        "DVD",
        "VHS",
        "MAGAZINE",
        "PHOTO",
        "PHOTOBOOK",
        "OTHER",
    }:
        return stored
    if isinstance(formats, str):
        formats = [formats]
    items = [str(item).strip() for item in (formats or []) if str(item).strip()]
    if not items:
        return None
    blob = " ".join(items)
    folded = blob.casefold()
    module = _identity_module()
    family = module.media_family(blob)
    shape = module.vinyl_shape(blob)
    if re.search(r"\bsacd\b|super\s+audio", folded):
        return "CD"
    if family == "cd":
        if re.search(r"box\s*set|boxset", folded):
            return "CD_BOX_SET"
        return "CD"
    if family == "cassette":
        return "CASSETTE"
    if family == "dvd" or family == "laserdisc":
        return "DVD"
    if shape == "seven":
        return "EP_7_INCH"
    if shape == "twelve":
        return "SINGLE_12_INCH"
    if shape == "lp" or family == "vinyl":
        return "LP"
    return None


def automatic_media_type(row: Any, options: tuple[str, ...]) -> str | None:
    """Listing EP / LP / CD wins over a Discogs pressing stored as Vinyl."""
    if review_lot_flag(
        _row_value(row, "title"),
        _row_value(row, "manual_bulk_lot"),
    ):
        hint_media, _hint_catalog, _bulk = title_classification(
            _row_value(row, "title")
        )
        mix = lot_mix_from_title(_row_value(row, "title"))
        lot_code = (
            "MIXED_BULK_LOT"
            if len(mix) >= 2
            else bulk_lot_choice(lot_format_name(hint_media))
        )
        lot_choice = _option_choice(
            lot_code,
            options,
        )
        if lot_choice:
            return lot_choice
    for name in ("effective_media_type", "media_type"):
        choice = _option_choice(_row_value(row, name), options)
        if choice:
            return choice
    hint_media, _hint_catalog, _bulk = title_classification(
        _row_value(row, "title")
    )
    hinted = _option_choice(hint_media, options)
    if hinted:
        return hinted
    resolved = discogs_identity.effective_listing_media(
        clean_text(_row_value(row, "media_type"))
        or clean_text(_row_value(row, "effective_media_type"))
        or None,
        _row_value(row, "title"),
    )
    return _option_choice(resolved, options)


def automatic_catalog(row: Any) -> str:
    """Printed pressing number, then a Discogs or seller runout when it adds one."""
    stored = clean_text(_row_value(row, "effective_catalog_number"))
    matrix = clean_text(_row_value(row, "effective_matrix_number"))
    if not matrix:
        report = parse_seller_report(_row_value(row, "seller_report_text"))
        matrix = clean_text(report.get("matrix"))
    shown = display_matrix_catalog(
        stored_catalog=stored,
        stored_matrix=matrix,
        title=_row_value(row, "title"),
    )
    return shown or stored or matrix


def automatic_region(row: Any, options: tuple[str, ...]) -> str | None:
    return _option_choice(_row_value(row, "effective_region"), options)


_TAPE_COUNT = re.compile(
    r"(?<!\d)(\d{1,2})\s*(?:本|巻|cassettes?|tapes?)",
    re.IGNORECASE,
)


def cassette_tape_count(title: Any) -> int:
    """Tapes in one cassette release.

    One tape unless the listing states another number. 通算20枚目 is the
    20th single in a series, not 20 tapes.
    """
    text = clean_text(title)
    for match in _TAPE_COUNT.finditer(text):
        if text[match.end(): match.end() + 1] == "目":
            continue
        count = int(match.group(1))
        if count > 0:
            return count
    if re.search(r"ダブル|double\s+cassette", text, re.IGNORECASE):
        return 2
    return 1


def automatic_disc_count(row: Any, media: Any = None) -> int:
    """Piece count for the form. A counted pile uses the amount written in the title.

    A cassette release is one tape unless the title states another number.
    """
    chosen = clean_text(media)
    if _is_cassette(chosen) and not bulk_lot_media(chosen):
        return cassette_tape_count(_row_value(row, "title"))
    lot = as_boolean(_row_value(row, "job_lot")) or review_lot_flag(
        _row_value(row, "title"),
        _row_value(row, "manual_bulk_lot"),
    )
    if lot:
        pieces = title_piece_count(_row_value(row, "title"))
        if pieces > 0:
            return pieces
    count = safe_int(_row_value(row, "effective_disc_count"))
    if count and count > 0:
        return count
    return 0


_PROMO_TEXT = re.compile(
    r"\bpromo\b|promotional|プロモ|見本|サンプル|white\s*label|\bsample\b",
    re.IGNORECASE,
)
_REISSUE_TEXT = re.compile(
    r"re-?issue|repress|再発|復刻",
    re.IGNORECASE,
)


def media_press_key(media_type: Any, format_detail: Any = None) -> str:
    """Group a 7\", LP, or CD with the other copies of that same format."""
    blob = f"{clean_text(media_type)} {clean_text(format_detail)}".casefold()
    if '7"' in blob or "7 inch" in blob or "ep_7_inch" in blob:
        return "EP_7_INCH"
    if "cassette" in blob:
        return "CASSETTE"
    if re.search(r"\bcd\b|shm", blob):
        return "CD"
    if "lp" in blob or "album" in blob:
        return "LP"
    return clean_text(media_type).upper() or "UNKNOWN"


def pressing_is_promo(
    generation: Any,
    format_detail: Any = None,
    title: Any = None,
) -> bool:
    if clean_text(generation).upper() == "PROMO":
        return True
    if _PROMO_TEXT.search(clean_text(format_detail)):
        return True
    return bool(_PROMO_TEXT.search(clean_text(title)))


def pressing_is_reissue(generation: Any, format_detail: Any = None) -> bool:
    if clean_text(generation).upper() == "REISSUE":
        return True
    return bool(_REISSUE_TEXT.search(clean_text(format_detail)))


def date_pressing_type(
    *,
    generation: Any,
    format_detail: Any,
    release_year: Any,
    earliest_year: Any,
    title: Any = None,
) -> str | None:
    """First pressing is the earliest release year. A later year is a later press.

    Promo / sample is the marketplace copy: the eBay or Buyee title says
    promo, プロモ, 見本, or サンプル. A Discogs format tag of Promo is not
    this copy, so a retail 7" stays a first pressing.
    A named reissue stays a later press even when it is the only copy stored.
    No year means the date is not established.
    A lone 2025 or 2026 is a sale date. That year on a copy of an older
    album, such as a 2026 pressing of a 1986 record, is a later press.
    """
    if _PROMO_TEXT.search(clean_text(title)):
        return "PROMO_SAMPLE"
    if pressing_is_reissue(generation, format_detail):
        return "REISSUE"
    if _identity_module().listing_names_audiophile_reissue(title):
        return "REISSUE"
    year = safe_int(release_year)
    earliest = safe_int(earliest_year)
    # A lone 2025 or 2026, with no older original, is the sale date.
    # The same year on a Discogs copy of a much older album is a later press.
    if year is None or year >= 2025:
        if (
            year is not None
            and earliest is not None
            and earliest < year
            and earliest < 2025
        ):
            return "REISSUE"
        return None
    if earliest is None or year <= earliest:
        return "FIRST_PRESSING"
    return "REISSUE"


def pressing_type_label(value: Any, release_year: Any = None) -> str:
    """Plain label. A later press shows its year, including a 2026 repress.

    A sale year is not printed as a first-press date.
    """
    year = safe_int(release_year)
    text = clean_text(value) or "Automatic / unset"
    if text == "FIRST_PRESSING":
        shown = None if year is not None and year >= 2025 else year
        return f"First pressing ({shown})" if shown else "First pressing"
    if text == "REISSUE":
        return f"Later press ({year})" if year else "Later press"
    if text == "PROMO_SAMPLE":
        return "Promo / sample"
    if text == "STANDARD":
        return "Standard (release date unknown)"
    return text


def _has_mark(text: str, folded: str, mark: str) -> bool:
    if mark.isascii():
        return re.search(rf"\b{re.escape(mark.casefold())}\b", folded) is not None
    return mark in text


def _stated_flag(
    text: str,
    yes_marks: tuple[str, ...],
    no_marks: tuple[str, ...],
) -> bool | None:
    if not text.strip():
        return None
    folded = text.casefold()
    if any(_has_mark(text, folded, mark) for mark in no_marks):
        return False
    if any(_has_mark(text, folded, mark) for mark in yes_marks):
        return True
    return None


def stated_completeness(notes: Any, title: Any) -> dict[str, bool]:
    """Yes/No only when the pressing notes or the listing actually say so."""
    note_text = clean_text(notes)
    title_text = clean_text(title)
    both = f"{note_text}\n{title_text}"
    found: dict[str, bool] = {}
    obi = _stated_flag(
        both,
        ("obi", "帯"),
        ("no obi", "without obi", "obi missing", "帯なし", "帯無し"),
    )
    if obi is not None:
        found["obi"] = obi
    insert = _stated_flag(
        both,
        ("lyrics", "lyric", "insert", "歌詞"),
        ("no insert", "without insert", "no lyric", "missing lyric"),
    )
    if insert is not None:
        found["insert"] = insert
    poster = _stated_flag(
        both,
        ("poster", "ポスター", "pin-up", "pinup", "ピンナップ"),
        ("no poster", "without poster"),
    )
    if poster is not None:
        found["poster"] = poster
    sticker = _stated_flag(
        both,
        ("sticker", "ステッカー", "シール"),
        ("no sticker", "without sticker"),
    )
    if sticker is not None:
        found["sticker"] = sticker
    sealed = _stated_flag(
        title_text,
        ("sealed", "unopened", "未開封", "shrink", "シュリンク"),
        ("resealed", "not sealed"),
    )
    if sealed is not None:
        found["sealed"] = sealed
    rental = _stated_flag(
        title_text,
        ("rental", "レンタル"),
        ("not rental", "no rental"),
    )
    if rental is not None:
        found["rental"] = rental
    return found


# Seller sheets use these as different steps. E- is not E, and EX- is not EX.
_GRADE_TOKENS = (
    "VG++",
    "NM",
    "EX+",
    "EX-",
    "VG+",
    "G+",
    "E+",
    "E-",
    "EX",
    "VG",
    "M",
    "E",
    "G",
    "F",
    "P",
)
# A grade after the label means that part is present. NONE / なし means it is not.
_PART_ABSENT = re.compile(
    r"(?i)^(none|no|n/?a|なし|無し|無|欠|欠品)\b"
)
_PART_PRESENT = re.compile(
    r"(?i)^(yes|attached|あり|有り|付|付き|有)\b"
)
# Yahoo writes 帯：E-FMT with no space, so the value is only a grade, not the next label.
_GRADE_VALUE = (
    r"(?:VG\+\+|NM-|NM|EX\+|EX-|VG\+|G\+|E\+|E-|EX|VG|M-|M|E|G|F|P|"
    r"NONE|NO|YES|N/?A|なし|無し|欠品|欠|無)"
)
_OBI_VALUE = re.compile(
    rf"(?i)(?:\bobi(?:\s+grading|_grading)?\b|帯)\s*[:：]\s*({_GRADE_VALUE})"
)
_INSERT_VALUE = re.compile(
    rf"(?i)(?:insert(?:\s+grading)?|lyric\s*sheets?|lyrics|歌詞カード|歌詞)\s*(?:is|[:：])\s*({_GRADE_VALUE})"
)
_POSTER_VALUE = re.compile(
    rf"(?i)(?:poster(?:\s+grading)?|ポスター|ピンナップ|pin-?up)\s*[:：]\s*({_GRADE_VALUE})"
)
_COVER_GRADE = re.compile(
    rf"(?i)(?:sleeve\s+grading|jacket|cover|sleeve|ジャケット|ジャケ)\s*(?:is|[:：])\s*({_GRADE_VALUE})"
)
_MEDIA_GRADE = re.compile(
    rf"(?i)(?:record\s+grading|record\s+condition|record|disc|disk|盤質|盤面|盤)\s*(?:is|[:：])\s*({_GRADE_VALUE})"
)
_OBI_BARE_NO = re.compile(r"帯なし|帯無し|(?i:without obi|no obi)")
_OBI_BARE_YES = re.compile(r"帯付|帯付き|帯あり|帯有り")
# CDs are graded as a jewel case and a disc, on A / B / C, not the vinyl scale.
# The shop's own CD scale: S sealed, A clean, B generally good, C a little worn, D heavily worn.
_CD_CASE = re.compile(r"(?i)(?:ケース|case)\s*[:：]\s*([SABCD])(?![A-Za-z])")
_CD_DISC = re.compile(r"(?i)(?:ディスク|disc)\s*[:：]\s*([SABCD])(?![A-Za-z])")
_SIDE_GRADE = re.compile(
    rf"(?i)\bside\s*[ab12]\s*[:：]\s*({_GRADE_VALUE})(?!\w)"
)
_SIDE_LINE = re.compile(
    r"(?is)\bside\s*([ab12])\s*[:：]\s*(.+?)(?="
    r"\s*(?:\bside\s*[ab12]\s*[:：])|"
    r"\s*(?:\b(?:my grading|payment terms|shipping|matrix|run-?out|dead\s*wax|deadwax)\b)|"
    r"$)"
)
_RUNOUT_LINE = re.compile(
    r"(?im)^[ \t]*(?:matrix(?:\s*/\s*run-?out)?|run-?out|dead\s*wax|deadwax)"
    r"\s*[:：]\s*(.+?)\s*$"
)
_CD_INSERT_NO = re.compile(
    r"(?i)インサートなし|ブックレットなし|歌詞カードなし|リーフレットなし|no booklet|no leaflet|no insert"
)
_CD_INSERT_YES = re.compile(
    r"(?i)ブックレット|リーフレット|歌詞カード|booklet|leaflet|インサートに|insert discol"
)
_CD_LETTERS = frozenset({"S", "A", "B", "C", "D"})
_SELLER_COMMENT = re.compile(
    r"(?is)(?:seller\s+notes|comments?|コメント)\s*[:：]\s*(.+?)(?=(?:商品番号|jan)\s*[:：]|$)"
)
# Cheap gate before the full regex suite. Most marketplace titles have no
# grade / accessory language; skipping them cuts Review cold-open parse cost.
_SELLER_REPORT_HINT = re.compile(
    r"(?i)帯|obi|insert|lyric|歌詞|ポスター|ピンナップ|pin-?up|jacket|sleeve|"
    r"cover|ジャケ|盤質|盤面|盤\s*[:：]|record\s+grading|sleeve\s+grading|"
    r"ケース\s*[:：]|disc\s*[:：]|ディスク\s*[:：]|side\s*[ab12]\s*[:：]|"
    r"booklet|leaflet|インサート|ブックレット|リーフレット|コメント|"
    r"seller\s+notes|without obi|no obi|sealed|シュリンク|レンタル|rental|"
    r"matrix|run-?out|dead\s*wax|VG\+?\+?|NM|EX[+\-]?|\bM-\b"
)


# A trailing comma is a pressing note (E-,ST), not part of the grade.
_GRADE_ALIASES = {
    "NM-": "NM",
    "M-": "M",
}


def _normalize_grade(raw: str) -> str | None:
    token = raw.upper().split("/")[0].strip().split()[0].split(",")[0]
    token = token.replace("＋", "+").replace("－", "-").replace("−", "-")
    if token in _GRADE_ALIASES:
        return _GRADE_ALIASES[token]
    for grade in _GRADE_TOKENS:
        if token == grade:
            return grade
    return None


def _part_presence(raw: str) -> bool | None:
    token = raw.strip().strip("“”\"'")
    if _PART_ABSENT.match(token):
        return False
    if _normalize_grade(token) or _PART_PRESENT.match(token):
        return True
    return None


def parse_seller_report(text: Any) -> dict[str, Any]:
    """Read a seller condition report. A lyric sheet is the insert.

    Facerecords states this on the eBay item page (Obi Grading, Sleeve
    Grading, Record Grading). The same shop states it in Japanese on Yahoo
    (帯, ジャケット, 盤), including the comment line under the translation.
    """
    body = clean_text(text)
    if not body:
        return {}
    if not _SELLER_REPORT_HINT.search(body):
        return {}
    found: dict[str, Any] = {}
    obi = _OBI_VALUE.search(body)
    if obi:
        presence = _part_presence(obi.group(1))
        if presence is not None:
            found["obi"] = presence
    insert = _INSERT_VALUE.search(body)
    if insert:
        presence = _part_presence(insert.group(1))
        if presence is not None:
            found["insert"] = presence
    poster = _POSTER_VALUE.search(body)
    if poster:
        presence = _part_presence(poster.group(1))
        if presence is not None:
            found["poster"] = presence
    jacket = _COVER_GRADE.search(body)
    if jacket:
        grade = _normalize_grade(jacket.group(1))
        if grade:
            found["cover"] = grade
    disc = _MEDIA_GRADE.search(body)
    if disc:
        grade = _normalize_grade(disc.group(1))
        if grade:
            found["media"] = grade
    comment = _SELLER_COMMENT.search(body)
    if comment:
        noted = stated_completeness("", comment.group(1))
        for key in ("obi", "insert", "poster", "rental", "sealed"):
            if key not in found and key in noted:
                found[key] = noted[key]
    case = _CD_CASE.search(body)
    if case and "cover" not in found:
        found["cover"] = case.group(1).upper()
    cd_disc = _CD_DISC.search(body)
    if cd_disc and "media" not in found:
        found["media"] = cd_disc.group(1).upper()
    if "obi" not in found:
        if _OBI_BARE_NO.search(body):
            found["obi"] = False
        elif _OBI_BARE_YES.search(body):
            found["obi"] = True
    if "insert" not in found:
        if _CD_INSERT_NO.search(body):
            found["insert"] = False
        elif _CD_INSERT_YES.search(body):
            found["insert"] = True
    for key, present in _parts_before_sheet(body).items():
        if key not in found:
            found[key] = present
    side_grades = [
        _normalize_grade(match.group(1))
        for match in _SIDE_GRADE.finditer(body)
    ]
    side_grades = [grade for grade in side_grades if grade]
    if "media" not in found and side_grades and len(set(side_grades)) == 1:
        found["media"] = side_grades[0]
    side_notes: list[str] = []
    for match in _SIDE_LINE.finditer(body):
        rest = re.sub(r"\s+", " ", match.group(2)).strip(" .,")
        grade = _normalize_grade(rest)
        token = rest.split()[0] if rest else ""
        if grade and rest.casefold() != token.casefold():
            side_notes.append(f"Side {match.group(1).upper()}: {rest}")
    if side_notes:
        found["side_notes"] = side_notes
    runout = _RUNOUT_LINE.search(body)
    if runout:
        etched = runout.group(1).strip(" .")
        if etched and _normalize_grade(etched) is None:
            found["matrix"] = etched
    return found


# A related-item title can say 帯付. The sheet is the labeled grade block.
_SHEET_START = re.compile(
    r"(?is)(?:condition details|コンディション詳細|"
    r"sleeve grading|obi grading|record grading|"
    r"record condition\s*[:：]|jacket\s*[:：]|"
    r"ジャケット\s*[:：]|盤質\s*[:：]|盤面\s*[:：]|帯\s*[:：]|"
    r"ケース\s*[:：]|ディスク\s*[:：]|(?<![A-Za-z])(?:case|disc)\s*[:：])"
)


def _parts_before_sheet(body: str) -> dict[str, bool]:
    """A short condition line such as *ORIGINAL OBI INSERT*, ahead of the grade sheet.

    The labeled grades already decided a part. This only fills a part the
    sheet did not mention. Used and Pre-Owned are not grades and not parts.
    """
    sheet = _SHEET_START.search(body)
    preamble = body[: sheet.start()] if sheet else body
    if not preamble.strip():
        return {}
    noted = stated_completeness("", preamble)
    return {key: noted[key] for key in ("obi", "insert", "poster") if key in noted}


def condition_sheet_text(text: Any) -> str | None:
    """The condition sheet from a listing page, when it states grades or parts."""
    body = clean_text(text)
    start = _SHEET_START.search(body) if body else None
    if start is None:
        return None
    sheet = body[start.start() : start.start() + 1800]
    report = parse_seller_report(sheet)
    if not any(key in report for key in ("cover", "media", "obi", "insert", "poster")):
        return None
    return sheet.strip()


def seller_condition_summary(text: Any) -> str:
    """Short line for the form. E- stays E-."""
    report = parse_seller_report(text)
    parts: list[str] = []
    cd_scale = report.get("cover") in _CD_LETTERS or report.get("media") in _CD_LETTERS
    if report.get("cover"):
        parts.append(
            f"{'Jewel case' if cd_scale else 'Jacket'} {report['cover']}"
        )
    if report.get("media"):
        parts.append(
            f"{'Disc' if cd_scale else 'Record'} {report['media']}"
        )
    if report.get("obi") is True:
        parts.append("with obi")
    elif report.get("obi") is False:
        parts.append("no obi")
    if report.get("insert") is True:
        parts.append("with booklet" if cd_scale else "with lyric sheet")
    elif report.get("insert") is False:
        parts.append("no booklet" if cd_scale else "no lyric sheet")
    return ", ".join(parts)


def catalog_reference(notes: Any, title: Any) -> dict[str, str]:
    """Which parts this catalog includes. A sticker belongs to a rental copy."""
    stated = stated_completeness(notes, title)
    included: list[str] = []
    if stated.get("obi"):
        included.append("obi")
    if stated.get("insert"):
        included.append("insert")
    poster = ""
    if stated.get("poster") is True:
        poster = "included"
        included.append("poster")
    elif included:
        poster = "not_included"
    if not included:
        return {"caption": "", "poster": poster}
    if len(included) == 1:
        names = included[0]
    else:
        names = ", ".join(included[:-1]) + " and " + included[-1]
    caption = f"This catalog includes {names}."
    if poster == "not_included":
        caption += " Poster is not part of it."
    caption += " Insert is the lyric sheet."
    caption += " A rental copy carries its own sticker."
    return {"caption": caption, "poster": poster}


def _is_seven_inch(media: Any) -> bool:
    return clean_text(media).upper() in {"EP_7_INCH", "7_INCH"}


def _is_cd(media: Any) -> bool:
    return clean_text(media).upper() in {
        "CD",
        "CD_BOX_SET",
        "SHM_CD",
        "SACD",
        "BLU_SPEC_CD",
        "CD_SINGLE_8CM",
    }


def _sleeve_caption(
    caption: str,
    stated: dict[str, bool],
    report: dict[str, Any],
    media: Any,
    image: Any,
) -> str:
    """A pictured 7" sleeve is the lyric sheet, when the report did not already say so."""
    if stated.get("insert") is not True or report.get("insert") is True:
        return caption
    if not _is_seven_inch(media) or not clean_text(image):
        return caption
    blob = caption.casefold()
    if "lyric" in blob or "insert" in blob:
        return caption
    sentence = "The sleeve photo includes the lyric sheet"
    if not caption:
        return sentence + "."
    return caption.rstrip(".") + ". " + sentence + "."


def _is_cassette(media: Any) -> bool:
    text = clean_text(media)
    if text.casefold() in {"cassette", "cassette box set"}:
        return True
    return text.upper() in CASSETTE_MEDIA


def obi_for_region(region: Any) -> bool:
    """An obi is the strip on a Japanese pressing. Other markets do not have one."""
    return clean_text(region) == "Japan"


def obi_label_for_region(label: str, region: Any) -> str:
    """A Hong Kong, Taiwan, or other set region never counts as having an obi."""
    if obi_for_region(region):
        return label
    if clean_text(region) and clean_text(region) != "Automatic / unset":
        return "No"
    if label == "Yes":
        return "No"
    return label


def obi_choice_value(selected: str) -> bool | None:
    """Map the Japan obi menu onto a nullable bool for save."""
    if selected == "Yes":
        return True
    if selected in {"No", MISSING_OBI, FACTORY_NO_OBI}:
        return False
    return None


def poster_choice_value(selected: str) -> bool | None:
    """Map the poster menu onto a nullable bool for save."""
    if selected in {"Yes", "Pin-up is the poster", "Poster only"}:
        return True
    if selected in {"No", MISSING_POSTER, MISSING_POSTER_ONLY, FACTORY_NO_POSTER}:
        return False
    return None


def obi_value_for_region(value: bool | None, region: Any) -> bool | None:
    """Saving a non-Japanese pressing stores obi as No."""
    named = clean_text(region)
    if named and named != "Automatic / unset" and not obi_for_region(named):
        return False
    return value


def market_catalog_parts(parts: set[str], region: Any) -> set[str]:
    """Drop obi from a catalog list when this copy is not a Japanese pressing."""
    if obi_for_region(region) or "obi" not in parts:
        return parts
    if not clean_text(region) or clean_text(region) == "Automatic / unset":
        return parts
    return {name for name in parts if name != "obi"}


def _obi_only_in_japan(
    stated: dict[str, bool],
    region: Any,
    report: dict[str, Any] | None = None,
) -> None:
    """A Hong Kong or Taiwan copy does not carry an obi, even if the notes mention one."""
    if obi_for_region(region):
        return
    if not clean_text(region) or clean_text(region) == "Automatic / unset":
        return
    stated["obi"] = False
    if report is not None:
        report.pop("obi", None)


def _cassette_defaults(stated: dict[str, bool], media: Any) -> None:
    """A cassette includes the lyric card. It has no obi and no poster.

    A seller note that already says otherwise is left as stated.
    """
    if not _is_cassette(media):
        return
    if "obi" not in stated:
        stated["obi"] = False
    if "poster" not in stated:
        stated["poster"] = False
    if "insert" not in stated:
        stated["insert"] = True
    if "rental" not in stated:
        stated["rental"] = False
    if stated.get("rental") is not True and "sticker" not in stated:
        stated["sticker"] = False


def _cassette_caption(caption: str, media: Any) -> str:
    if not _is_cassette(media):
        return caption
    if "lyric card" in caption.casefold():
        return caption
    sentence = "A cassette includes a lyric card. Obi and poster are not part of it"
    if not caption:
        return sentence + "."
    return caption.rstrip(".") + ". " + sentence + "."


def _seven_inch_insert_from_sleeve(stated: dict[str, bool], media: Any, image: Any) -> None:
    """A pictured 7" sleeve includes the lyric sheet, unless the report says it does not."""
    if not _is_seven_inch(media) or not clean_text(image):
        return
    if stated.get("insert") is False:
        return
    stated["insert"] = True


RECENT_CHANGE_DAYS = 7


_ADJUSTED_FIELDS = (
    "manual_media_type",
    "manual_catalog_number",
    "manual_region",
    "manual_disc_count",
    "manual_pressing_type",
    "manual_pressing_group",
    "manual_condition_media",
    "manual_condition_cover",
    "manual_obi",
    "manual_insert_present",
    "manual_poster_present",
    "manual_sealed",
    "manual_completeness_notes",
    "manual_collector_notes",
    "manual_verdict",
    "manual_importance_score",
    "manual_bulk_lot",
)
PROGRESS_TOUCHED = "Touched"
PROGRESS_ADJUSTED = "Adjusted"
PROGRESS_PROCESSED = "Processed"
PROGRESS_NOT_DONE = "Not done"
LOT_PROGRESS_ALL = "All"


def _field_present(value: Any) -> bool:
    if is_missing(value):
        return False
    try:
        return not bool(pd.isna(value))
    except (TypeError, ValueError):
        return True


def _stamp_key(value: Any) -> str:
    if not _field_present(value):
        return ""
    parsed = pd.to_datetime(value, utc=True, errors="coerce")
    if pd.isna(parsed):
        return str(value)
    return pd.Timestamp(parsed).isoformat()


def _saved_stamp_series(frame: pd.DataFrame) -> pd.Series | None:
    """One save-time column. A joined account row can repeat the name."""
    if frame is None or frame.empty or "collector_updated_at" not in frame.columns:
        return None
    selected = frame.loc[:, "collector_updated_at"]
    if isinstance(selected, pd.DataFrame):
        selected = selected.iloc[:, -1]
    return selected


def mass_saved_stamps(frame: pd.DataFrame) -> set[str]:
    """Timestamps written onto many rows at once are not a review."""
    selected = _saved_stamp_series(frame)
    if selected is None:
        return set()
    keys = selected.map(_stamp_key)
    counts = keys[keys.ne("")].value_counts()
    return {key for key, count in counts.items() if int(count) >= 20}


_LOT_MEDIA_OPTIONS = (
    "Automatic / unset",
    "LP_BULK_LOT",
    "CD_BULK_LOT",
    "EP_BULK_LOT",
    "CASSETTE_BULK_LOT",
    "MIXED_BULK_LOT",
    "MAGAZINE_BULK_LOT",
    "BULK_LOT",
    "LP",
    "EP_7_INCH",
    "SINGLE_12_INCH",
    "CD",
    "CD_BOX_SET",
    "CASSETTE",
    "DVD",
    "VHS",
    "MAGAZINE",
    "PHOTO",
    "PHOTOBOOK",
    "OTHER",
)
_LOT_VERDICT_OPTIONS = (
    "Automatic / unset",
    "PASS",
    "WATCH",
    "REFERENCE_ONLY",
    "REJECT",
)


LOT_REFERENCE_CONDITION = "VG+"
LOT_REFERENCE_VERDICT = "REFERENCE_ONLY"


def counted_reference_lot(row: Any) -> bool:
    """A past pile whose title counts the pieces and names the format.

    These repeats are reference stock. The grade and verdict can start
    filled so the collector does not set the same pair on every one.
    """
    if title_piece_count(_row_value(row, "title")) <= 0:
        return False
    lot = as_boolean(_row_value(row, "job_lot")) or review_lot_flag(
        _row_value(row, "title"),
        _row_value(row, "manual_bulk_lot"),
    )
    if not lot:
        return False
    media = form_choice(
        _row_value(row, "manual_media_type"),
        automatic_media_type(row, _LOT_MEDIA_OPTIONS),
        _LOT_MEDIA_OPTIONS,
    )
    return bool(_lot_entry(media) and media != "BULK_LOT")


def automatic_lot_condition(row: Any) -> str | None:
    """A grade already on the sale, otherwise VG+ for a counted pile."""
    stated = _lot_entry(_row_value(row, "effective_condition_media"))
    grades = condition_grade_options("both")
    if stated in grades:
        return stated
    if counted_reference_lot(row):
        return LOT_REFERENCE_CONDITION
    return None


def automatic_lot_verdict(row: Any) -> str | None:
    """Reference only for a counted past pile. A saved verdict still wins."""
    if counted_reference_lot(row):
        return LOT_REFERENCE_VERDICT
    return None


def _lot_entry(value: Any) -> str:
    text = clean_text(value)
    if text.casefold() in {"", "automatic / unset", "automatic", "unset"}:
        return ""
    return text


def lot_fields_still_open(row: Any) -> list[str]:
    """Media type, piece count, condition, and verdict still blank on a lot.

    A prefilled value counts. Saving it does not copy that value into a
    manual column, so the form can be full while the manual column is empty.
    """
    missing: list[str] = []
    media = form_choice(
        _row_value(row, "manual_media_type"),
        automatic_media_type(row, _LOT_MEDIA_OPTIONS),
        _LOT_MEDIA_OPTIONS,
    )
    if not _lot_entry(media):
        missing.append("media type")
    count = form_disc_count(
        _row_value(row, "manual_disc_count"),
        automatic_disc_count(row),
    )
    if count is None or count <= 0:
        missing.append("piece count")
    condition = form_choice(
        _row_value(row, "manual_condition_media"),
        automatic_lot_condition(row),
        condition_grade_options("both"),
    )
    if not _lot_entry(condition):
        missing.append("condition")
    verdict = form_choice(
        _row_value(row, "manual_verdict"),
        automatic_lot_verdict(row),
        _LOT_VERDICT_OPTIONS,
    )
    if not _lot_entry(verdict):
        missing.append("verdict")
    return missing


def review_progress(
    row: Any,
    *,
    ignore_times: set[str] | None = None,
) -> tuple[str, str, str]:
    """Glyph, filter name, and hover line for one listing.

    A bulk lot is processed when the media type, piece count, condition,
    and verdict on the form are filled. A prefilled value counts. Any one
    of those still empty means it is not done yet. Other sales keep the
    edited mark, then the opened mark.
    """
    getter = row.get if hasattr(row, "get") else lambda _name, default=None: default
    if as_boolean(getter("job_lot")):
        missing = lot_fields_still_open(row)
        if missing:
            return "", PROGRESS_NOT_DONE, "Still to fill: " + ", ".join(missing)
        return (
            "✓",
            PROGRESS_PROCESSED,
            "Media type, piece count, condition, and verdict are filled.",
        )
    ignored = ignore_times or set()
    adjusted = any(_field_present(_row_value(row, name)) for name in _ADJUSTED_FIELDS)
    filled = clean_text(_row_value(row, "identity_status")) in {
        "filled_auto",
        "filled_manual",
    }
    touched = False
    for name in (
        "collector_updated_at",
        "identity_status_changed_at",
        "identity_filled_at",
        "seller_report_updated_at",
    ):
        value = getter(name)
        if not _field_present(value):
            continue
        if name == "collector_updated_at" and _stamp_key(value) in ignored:
            continue
        touched = True
        break
    if adjusted:
        return "✎", PROGRESS_ADJUSTED, "Edited"
    if filled or touched:
        return "✓", PROGRESS_PROCESSED, "Processed"
    return "", "", ""


def recent_change_facts(
    stamps: list[tuple[str, Any]],
    *,
    now: Any = None,
) -> tuple[str, str, pd.Timestamp | None]:
    """The week mark, the hover line, and the latest change time."""
    moment = pd.Timestamp.now(tz="UTC") if now is None else pd.Timestamp(now)
    if moment.tzinfo is None:
        moment = moment.tz_localize("UTC")
    else:
        moment = moment.tz_convert("UTC")
    latest = None
    label = ""
    for name, value in stamps:
        if is_missing(value):
            continue
        stamp = pd.to_datetime(value, utc=True, errors="coerce")
        if pd.isna(stamp):
            continue
        if latest is None or stamp > latest:
            latest = stamp
            label = name
    if latest is None or moment - latest > pd.Timedelta(days=RECENT_CHANGE_DAYS):
        return "", "", None
    shown = latest.strftime("%d %b %Y").lstrip("0")
    return "●", f"{label} {shown}", latest


def recent_change_mark(
    stamps: list[tuple[str, Any]],
    *,
    now: Any = None,
) -> tuple[str, str]:
    """A mark on a row that changed in the last week, and the date for the hover."""
    mark, detail, _when = recent_change_facts(stamps, now=now)
    return mark, detail


def _seal_and_rental(stated: dict[str, bool], report: dict[str, Any]) -> None:
    """Sealed is No unless the listing says so. A rental copy has its sticker."""
    if report.get("rental") is True:
        stated["rental"] = True
    if report.get("sealed") is True:
        stated["sealed"] = True
    if stated.get("rental") is True:
        stated["sticker"] = True
    if stated.get("sealed") is not True:
        stated["sealed"] = False


def _merge_report_parts(
    stated: dict[str, bool],
    report: dict[str, Any],
    media: Any,
    catalog_poster: str,
) -> tuple[dict[str, bool], str]:
    """Seller report wins for this copy. A poster the catalog never included stays unset."""
    for key in ("obi", "insert", "poster"):
        if key in report:
            stated[key] = bool(report[key])
    poster = catalog_poster
    if report.get("poster") is True:
        poster = "included"
    elif report.get("poster") is False and poster != "included":
        stated.pop("poster", None)
        if _is_seven_inch(media):
            poster = "not_included"
    elif _is_seven_inch(media) and poster != "included":
        poster = "not_included"
    return stated, poster


def _copy_caption(catalog_caption: str, report: dict[str, Any], media: Any) -> str:
    """Say what the catalog includes and what the seller report already answered."""
    parts: list[str] = []
    if catalog_caption:
        text = catalog_caption
        if report.get("poster") is True:
            text = text.replace(" Poster is not part of it.", "")
        parts.append(text.rstrip("."))
    elif _is_seven_inch(media) and report.get("poster") is not True:
        parts.append('Poster is not part of this 7" single')
        parts.append("Insert is the lyric sheet")
    blob = " ".join(parts).casefold()
    if report.get("obi") is False and "no obi" not in blob:
        parts.append("The seller report says there is no obi")
    elif report.get("obi") is True and "obi" not in blob:
        parts.append("The seller report includes an obi")
    if report.get("insert") is False and "lyric" not in blob and "booklet" not in blob:
        parts.append(
            "The seller report says there is no booklet"
            if _is_cd(media)
            else "The seller report says there is no lyric sheet"
        )
    elif report.get("insert") is True and "insert" not in blob and "lyric" not in blob:
        parts.append(
            "The seller report includes a booklet"
            if _is_cd(media)
            else "The seller report includes a lyric sheet"
        )
    if report.get("poster") is True and "poster" not in blob:
        parts.append("The seller report includes a poster")
    if not parts:
        return ""
    if not any("rental copy" in part for part in parts):
        parts.append("A rental copy carries its own sticker")
    return ". ".join(part.rstrip(".") for part in parts) + "."


def _join_names(names: list[str]) -> str:
    if len(names) == 1:
        return names[0]
    return ", ".join(names[:-1]) + " and " + names[-1]


def _positive_catalog_parts(notes: Any, title: Any, seller: Any) -> set[str]:
    """Parts the catalog includes. A missing part on one copy does not remove it."""
    stated = stated_completeness(notes, title)
    report = parse_seller_report(seller)
    parts: set[str] = set()
    for key in ("obi", "insert", "poster"):
        if stated.get(key) is True or report.get(key) is True:
            parts.add(key)
    return parts


def _disc_and_jacket(media: Any) -> list[str]:
    named = clean_text(media).upper()
    if named in CD_MEDIA:
        return ["jewel case", "disc"]
    if named in LP_MEDIA or named in SEVEN_INCH_MEDIA or named == "VINYL":
        return ["sleeve", "record"]
    return []


def copy_status_label(parts: set[str], stated: dict[str, bool]) -> str:
    """Complete, missing a catalog part, or the listing never said."""
    order = ("obi", "insert", "poster")
    labels = {"obi": "obi", "insert": "lyric sheet", "poster": "poster"}
    included = [key for key in order if key in parts]
    if not included:
        return ""
    missing = [labels[key] for key in included if stated.get(key) is False]
    unstated = [labels[key] for key in included if key not in stated]
    if not missing and not unstated:
        return "Complete"
    if missing and not unstated:
        return "Missing " + _join_names(missing)
    if unstated and not missing and len(unstated) == len(included):
        return "Not stated"
    bits: list[str] = []
    if missing:
        bits.append("Missing " + _join_names(missing))
    if unstated:
        phrase = _join_names(unstated) + " not stated"
        if not bits:
            phrase = phrase[:1].upper() + phrase[1:]
        bits.append(phrase)
    return "; ".join(bits)


def pressing_copy_caption(parts: set[str], stated: dict[str, bool], media: Any) -> str:
    """Catalog reference, then whether this copy has those parts."""
    extras = [name for name in ("obi", "insert", "poster") if name in parts]
    base = _disc_and_jacket(media)
    sentences: list[str] = []
    if extras:
        sentences.append("This catalog includes " + _join_names(extras))
    if base:
        verb = "is" if len(base) == 1 else "are"
        sentences.append("The " + _join_names(base) + f" {verb} part of it")
    if "insert" in parts:
        sentences.append(
            "Insert is the booklet" if _is_cd(media) else "Insert is the lyric sheet"
        )
    if extras and "poster" not in parts:
        sentences.append("Poster is not part of it")
    status = copy_status_label(parts, stated)
    if status == "Complete":
        sentences.append("This copy is complete")
    elif status == "Not stated":
        sentences.append("This listing does not say whether those parts are here")
    elif status.startswith("Missing ") and " not stated" not in status:
        sentences.append("This copy is missing " + status[len("Missing ") :])
    elif status:
        sentences.append(status[:1].upper() + status[1:])
    sentences.append("A rental copy carries its own sticker")
    return ". ".join(sentences) + "."


def apply_pressing_copy_facts(
    listings: pd.DataFrame,
    pressings: pd.DataFrame,
) -> pd.DataFrame:
    """Fill pressing type and completeness from the press date and notes."""
    frame = listings.copy()
    if frame.empty or pressings.empty or "pressing_id" not in frame.columns:
        return frame
    facts = pressings.copy()
    facts["pressing_id"] = [safe_int(value) for value in facts["id"]]
    facts["release_year_num"] = pd.to_numeric(facts["release_year"], errors="coerce")
    facts["media_key"] = [
        media_press_key(media, detail)
        for media, detail in zip(
            facts.get("media_type", pd.Series(dtype=str)),
            facts.get("format_detail", pd.Series(dtype=str)),
            strict=False,
        )
    ]
    facts["promo"] = [
        pressing_is_promo(generation, detail)
        for generation, detail in zip(
            facts.get("generation", pd.Series(dtype=str)),
            facts.get("format_detail", pd.Series(dtype=str)),
            strict=False,
        )
    ]
    facts["reissue"] = [
        pressing_is_reissue(generation, detail)
        for generation, detail in zip(
            facts.get("generation", pd.Series(dtype=str)),
            facts.get("format_detail", pd.Series(dtype=str)),
            strict=False,
        )
    ]
    eligible = facts[
        ~facts["promo"]
        & ~facts["reissue"]
        & facts["release_year_num"].notna()
        & facts["discogs_master_id"].notna()
    ]
    earliest: dict[tuple[Any, str], int] = {}
    if not eligible.empty:
        grouped = eligible.groupby(
            ["discogs_master_id", "media_key"],
            dropna=False,
        )["release_year_num"].min()
        for key, year in grouped.items():
            master_key = safe_int(key[0])
            if master_key is None:
                continue
            earliest[(master_key, str(key[1]))] = int(year)

    by_id_frame = (
        facts.loc[facts["pressing_id"].map(lambda value: value is not None)]
        .drop_duplicates(subset=["pressing_id"], keep="first")
        .set_index("pressing_id")
    )
    by_id: dict[int, Any] = {
        int(pressing_id): row
        for pressing_id, row in by_id_frame.iterrows()
    }
    type_column = (
        "effective_pressing_type"
        if "effective_pressing_type" in frame.columns
        else None
    )
    completeness_columns = {
        "obi": "effective_obi",
        "insert": "effective_insert_present",
        "poster": "effective_poster_present",
        "sticker": "effective_sticker",
        "sealed": "effective_sealed",
        "rental": "effective_rental",
    }
    types: list[Any] = []
    stated_rows: list[dict[str, bool]] = []
    captions: list[str] = []
    statuses: list[str] = []
    poster_reference: list[str] = []
    cover_grades: list[Any] = []
    media_grades: list[Any] = []
    titles = frame["title"] if "title" in frame.columns else [""] * len(frame)
    seller_text = (
        frame["seller_report_text"]
        if "seller_report_text" in frame.columns
        else [""] * len(frame)
    )
    stored_media = (
        frame["media_type"] if "media_type" in frame.columns else [""] * len(frame)
    )
    if "effective_media_type" in frame.columns:
        media_values = [
            clean_text(effective) or clean_text(stored)
            for effective, stored in zip(
                frame["effective_media_type"],
                stored_media,
                strict=False,
            )
        ]
    else:
        media_values = stored_media
    images = frame["image_url"] if "image_url" in frame.columns else [""] * len(frame)
    regions = (
        frame["effective_region"]
        if "effective_region" in frame.columns
        else [""] * len(frame)
    )
    seller_report_cache: dict[str, dict[str, Any]] = {}

    def _seller_report(title: Any, seller: Any) -> dict[str, Any]:
        body = f"{clean_text(title)}\n{clean_text(seller)}"
        cached = seller_report_cache.get(body)
        if cached is not None:
            return cached
        parsed = parse_seller_report(body)
        seller_report_cache[body] = parsed
        return parsed

    included_by_pressing: dict[int, set[str]] = {}
    for pressing_id, title, seller in zip(
        frame["pressing_id"],
        titles,
        seller_text,
        strict=False,
    ):
        pressing_key = safe_int(pressing_id)
        if pressing_key is None:
            continue
        notes = ""
        fact = by_id.get(pressing_key)
        if fact is not None:
            notes = fact.get("notes")
        included_by_pressing.setdefault(pressing_key, set()).update(
            _positive_catalog_parts(notes, title, seller)
        )

    def _row_caption(
        pressing_key: int | None,
        stated: dict[str, bool],
        report: dict[str, Any],
        media: Any,
        image: Any,
        fallback: str,
        pressing_media: Any = "",
        region: Any = "",
    ) -> tuple[str, str]:
        parts = market_catalog_parts(
            (
                included_by_pressing.get(pressing_key, set())
                if pressing_key is not None
                else set()
            ),
            region,
        )
        named = clean_text(media) or clean_text(pressing_media)
        if parts:
            caption = pressing_copy_caption(parts, stated, named)
        else:
            caption = _copy_caption(fallback, report, media)
        caption = _cassette_caption(caption, named or media)
        return (
            _sleeve_caption(caption, stated, report, media, image),
            copy_status_label(parts, stated),
        )

    for pressing_id, title, current, seller, media, image, region in zip(
        frame["pressing_id"],
        titles,
        frame[type_column] if type_column else [None] * len(frame),
        seller_text,
        media_values,
        images,
        regions,
        strict=False,
    ):
        pressing_key = safe_int(pressing_id)
        fact = by_id.get(pressing_key) if pressing_key is not None else None
        report = _seller_report(title, seller)
        if fact is None:
            types.append(current)
            stated = stated_completeness("", title)
            stated.pop("sticker", None)
            if stated.get("poster") is False:
                stated.pop("poster")
            reference = catalog_reference("", title)
            parts = (
                included_by_pressing.get(pressing_key, set())
                if pressing_key is not None
                else set()
            )
            poster_source = (
                ("included" if "poster" in parts else "not_included")
                if parts
                else reference["poster"]
            )
            stated, poster = _merge_report_parts(
                stated,
                report,
                media,
                poster_source,
            )
            _seven_inch_insert_from_sleeve(stated, media, image)
            _seal_and_rental(stated, report)
            _cassette_defaults(stated, media)
            _obi_only_in_japan(stated, region, report)
            stated_rows.append(stated)
            caption, status = _row_caption(
                pressing_key,
                stated,
                report,
                media,
                image,
                reference["caption"],
                region=region,
            )
            captions.append(caption)
            statuses.append(status)
            poster_reference.append(poster)
            cover_grades.append(report.get("cover"))
            media_grades.append(report.get("media"))
            continue
        master = safe_int(fact.get("discogs_master_id"))
        media_key = fact.get("media_key")
        earliest_year = None
        if master is not None:
            earliest_year = earliest.get((master, str(media_key)))
        copy_year = safe_int(fact.get("release_year"))
        original_year = safe_int(fact.get("original_release_year"))
        if (
            copy_year is not None
            and copy_year >= 2025
            and original_year is not None
            and original_year < 2025
            and (earliest_year is None or original_year < earliest_year)
        ):
            earliest_year = original_year
        listing_text = "\n".join(
            part
            for part in (clean_text(title), clean_text(seller))
            if part
        )
        decided = date_pressing_type(
            generation=fact.get("generation"),
            format_detail=fact.get("format_detail"),
            release_year=fact.get("release_year"),
            earliest_year=earliest_year,
            title=listing_text,
        )
        current_text = clean_text(current).upper()
        if decided and current_text in {"", "STANDARD"}:
            types.append(decided)
        else:
            types.append(current)
        stated = stated_completeness(fact.get("notes"), title)
        stated.pop("sticker", None)
        if stated.get("poster") is False:
            stated.pop("poster")
        reference = catalog_reference(fact.get("notes"), title)
        parts = included_by_pressing.get(pressing_key, set()) if pressing_key is not None else set()
        poster_source = (
            ("included" if "poster" in parts else "not_included")
            if parts
            else reference["poster"]
        )
        stated, poster = _merge_report_parts(
            stated,
            report,
            media,
            poster_source,
        )
        _seven_inch_insert_from_sleeve(stated, media, image)
        _seal_and_rental(stated, report)
        _cassette_defaults(
            stated,
            clean_text(media) or clean_text(fact.get("media_type")),
        )
        _obi_only_in_japan(stated, region, report)
        stated_rows.append(stated)
        caption, status = _row_caption(
            pressing_key,
            stated,
            report,
            clean_text(media) or clean_text(fact.get("media_type")),
            image,
            reference["caption"],
            fact.get("media_type"),
            region,
        )
        captions.append(caption)
        statuses.append(status)
        poster_reference.append(poster)
        cover_grades.append(report.get("cover"))
        media_grades.append(report.get("media"))
    if type_column:
        frame[type_column] = types
    for key, column in completeness_columns.items():
        if column not in frame.columns:
            continue
        filled = []
        for current, stated in zip(frame[column], stated_rows, strict=False):
            if is_missing(current) and key in stated:
                filled.append(stated[key])
            else:
                filled.append(current)
        frame[column] = filled
    if "effective_rental" in frame.columns and "effective_sticker" in frame.columns:
        frame["effective_sticker"] = [
            True
            if not is_missing(rental) and as_boolean(rental)
            else False
            if not is_missing(rental)
            else sticker
            for rental, sticker in zip(
                frame["effective_rental"],
                frame["effective_sticker"],
                strict=False,
            )
        ]
    frame["catalog_completeness"] = captions
    frame["catalog_poster"] = poster_reference
    frame["copy_status"] = statuses
    manual_for_grade = {
        "effective_condition_cover": "manual_condition_cover",
        "effective_condition_media": "manual_condition_media",
    }
    for column, grades in (
        ("effective_condition_cover", cover_grades),
        ("effective_condition_media", media_grades),
    ):
        if column not in frame.columns:
            continue
        manual_name = manual_for_grade[column]
        manuals = (
            frame[manual_name]
            if manual_name in frame.columns
            else [None] * len(frame)
        )
        frame[column] = [
            grade if grade and is_missing(manual) else current
            for current, grade, manual in zip(
                frame[column],
                grades,
                manuals,
                strict=False,
            )
        ]
    return frame


def automatic_pressing_type(row: Any, options: tuple[str, ...]) -> str | None:
    """Matched pressings follow Discogs years: oldest year is first pressing.

    STANDARD / UNKNOWN is not a real default — only promo, later press, or
    first pressing from the release-year range.
    """
    status = clean_text(_row_value(row, "identity_status")).lower()
    if status not in {"filled_auto", "filled_manual"} and is_missing(
        _row_value(row, "pressing_id")
    ):
        return None
    current = _option_choice(_row_value(row, "effective_pressing_type"), options)
    copy_year = safe_int(_row_value(row, "effective_release_year"))
    earliest = safe_int(_row_value(row, "original_release_year"))
    if earliest is None:
        earliest = copy_year
    decided = date_pressing_type(
        generation=_row_value(row, "generation") or current,
        format_detail=_row_value(row, "format_detail"),
        release_year=copy_year,
        earliest_year=earliest,
        title=_row_value(row, "title"),
    )
    if decided and (not current or current == "STANDARD"):
        return decided if decided in options else _option_choice(decided, options)
    if current and current != "STANDARD":
        return current
    return decided if decided in options else _option_choice(decided, options)


def automatic_sale_type(row: Any, options: tuple[str, ...]) -> str | None:
    for name in ("auction_format", "sale_type_display"):
        choice = _option_choice(_row_value(row, name), options)
        if choice and choice != "UNKNOWN":
            return choice
    return None


def automatic_pressing_group(row: Any) -> str:
    return clean_text(_row_value(row, "pressing_token"))


def form_choice(manual: Any, automatic: str | None, options: tuple[str, ...]) -> str | None:
    """Manual override when set; otherwise the known automatic fact."""
    chosen = _option_choice(manual, options)
    if chosen:
        return chosen
    if automatic in options:
        return automatic
    return None


def form_text(manual: Any, automatic: str) -> str:
    text = clean_text(manual)
    return text or automatic


def form_disc_count(manual: Any, automatic: int) -> int:
    count = safe_int(manual)
    if count and count > 0:
        return count
    return automatic


def form_flag(row: Any, manual_name: str, effective_name: str) -> Any:
    manual = _row_value(row, manual_name)
    if not is_missing(manual):
        return manual
    return _row_value(row, effective_name)


def keep_manual_choice(submitted: Any, automatic: str | None) -> str | None:
    """Leave NULL when the form is still showing the automatic fact."""
    if is_missing(submitted) or str(submitted) == "Automatic / unset":
        return None
    choice = str(submitted)
    if automatic and choice == automatic:
        return None
    return choice


def keep_manual_text(submitted: Any, automatic: str) -> str | None:
    text = clean_text(submitted)
    if not text:
        return None
    if automatic and text == automatic:
        return None
    return text


def keep_manual_count(submitted: Any, automatic: int) -> int | None:
    count = safe_int(submitted)
    if not count or count <= 0:
        return None
    if automatic and count == automatic:
        return None
    return count


def save_choice(
    submitted: Any,
    automatic: str | None,
    *,
    manual_already: bool,
) -> str | None:
    """Keep an existing override. Do not freeze a prefilled automatic fact."""
    if manual_already:
        if is_missing(submitted) or str(submitted) == "Automatic / unset":
            return None
        return str(submitted)
    return keep_manual_choice(submitted, automatic)


def save_text(submitted: Any, automatic: str, *, manual_already: bool) -> str | None:
    if manual_already:
        return clean_text(submitted) or None
    return keep_manual_text(submitted, automatic)


def save_count(submitted: Any, automatic: int, *, manual_already: bool) -> int | None:
    if manual_already:
        count = safe_int(submitted)
        if not count or count <= 0:
            return None
        return count
    return keep_manual_count(submitted, automatic)


def save_flag(
    submitted: bool | None,
    automatic: Any,
    *,
    manual_already: bool,
) -> bool | None:
    if manual_already:
        return submitted
    return keep_manual_flag(submitted, automatic)


def keep_manual_flag(submitted: bool | None, automatic: Any) -> bool | None:
    if submitted is None:
        return None
    if is_missing(automatic):
        return submitted
    if bool(submitted) == as_boolean(automatic):
        return None
    return submitted


def as_boolean(value: Any) -> bool:
    """Normalize common boolean representations."""
    if isinstance(value, bool):
        return value

    if is_missing(value):
        return False

    return str(value).strip().lower() in {
        "1",
        "true",
        "t",
        "yes",
        "y",
    }


def normalize_pressing_token(value: Any) -> str:
    """Normalize catalog or matrix text into a stable grouping token."""
    text = clean_text(value).upper()

    if not text:
        return ""

    tokens: list[str] = []

    for match in CATALOG_PATTERN.finditer(text):
        token = re.sub(
            r"[^A-Z0-9]",
            "",
            match.group(0).upper(),
        )

        if token.isdigit() and len(token) < 6:
            continue

        if token and token not in tokens:
            tokens.append(token)

    if tokens:
        return "|".join(tokens[:4])

    fallback = re.sub(
        r"[^A-Z0-9]",
        "",
        text,
    )

    if len(fallback) < 4:
        return ""

    return fallback[:80]


def _identity_module():
    """Load Discogs helpers, reloading only when the module file changed."""
    from auction_etl.streamlit_reload import reload_modules_if_changed

    module = discogs_identity
    reload_modules_if_changed(
        (module,),
        cache_key="_auction_etl_review_support_identity",
    )
    extract = getattr(module, "extract_release_year", None)
    junk = getattr(module, "is_junk_catalog", None)
    artist_key = getattr(module, "canonical_artist_key", None)
    if (
        extract is None
        or junk is None
        or artist_key is None
        or not junk("SEP-23")
    ):
        module = importlib.reload(module)
        globals()["discogs_identity"] = module
    return module


def extract_release_year(title: Any) -> int | None:
    """Year of the copy for sale: 復刻 year when marked, else original 19xx年."""
    return _identity_module().extract_release_year(title)


def display_release_year(
    *,
    pressing_year: Any = None,
    title: Any = None,
    listing_year: Any = None,
) -> int | None:
    """Show the copy's year, not a leftover Discogs reissue year."""
    module = _identity_module()
    claimed = module.extract_release_year(title)
    stored: int | None = None
    for raw in (pressing_year, listing_year):
        try:
            if raw is None or str(raw).strip() == "":
                continue
            stored = int(str(raw).strip()[:4])
            break
        except (TypeError, ValueError):
            continue
    if claimed is None:
        if stored is not None and stored >= 2025:
            return None
        return stored
    if stored is None:
        return claimed
    if module.listing_wants_original_pressing(str(title or "")) and stored >= claimed + 8:
        return claimed
    return stored


def pressing_menu_year(
    *,
    pressing_year: Any = None,
    title: Any = None,
    pressing_type: Any = None,
) -> int | None:
    """Year printed on the pressing menu and the year line.

    A bare 2025 or 2026 stays hidden. A later press of an older album shows
    the Discogs year of this copy, including a 2026 repress.
    """
    shown = display_release_year(pressing_year=pressing_year, title=title)
    if shown is not None:
        return shown
    if clean_text(pressing_type).upper() != "REISSUE":
        return None
    return safe_int(pressing_year)


def _catalog_helpers():
    """Load catalog helpers, reloading if Streamlit cached a stale module."""
    module = _identity_module()
    return module.catalog_token, module.fold_catalog, module.is_junk_catalog


def display_listing_catalog(*, stored: Any, title: Any) -> str:
    """Show a real catno; never an eBay sold date or price SKU."""
    module = _identity_module()
    catalog_token, _fold, is_junk_catalog = (
        module.catalog_token,
        module.fold_catalog,
        module.is_junk_catalog,
    )
    text = clean_text(title)
    stored_text = clean_text(stored)
    leftover_reissue = module.listing_wants_original_pressing(
        text
    ) and module.is_modern_reissue_catalog(stored_text)
    if (
        stored_text
        and not leftover_reissue
        and not is_junk_catalog(stored_text, title=text or None)
    ):
        return stored_text
    hint = catalog_token(title=text or None) or ""
    if hint and not is_junk_catalog(hint, title=text or None):
        return hint
    return ""


def display_matrix_catalog(
    *,
    stored_catalog: Any,
    stored_matrix: Any,
    title: Any,
) -> str:
    """Show catalog, then Discogs matrix runouts when they add information."""
    catalog = display_listing_catalog(stored=stored_catalog, title=title)
    matrix = clean_text(stored_matrix)
    if catalog and matrix:
        catalog_token, fold_catalog, _junk = _catalog_helpers()
        if fold_catalog(catalog) == fold_catalog(matrix):
            return catalog
        return f"{catalog} · {matrix}"
    return catalog or matrix


def _media_helpers():
    """Load media helpers, reloading only when the classifier file changed."""
    import auction_etl.classifiers.media as module
    from auction_etl.streamlit_reload import reload_modules_if_changed

    reload_modules_if_changed(
        (module,),
        cache_key="_auction_etl_review_support_media",
    )
    if not hasattr(module, "is_job_lot"):
        module = importlib.reload(module)
    return module.classify_media_details, module.is_job_lot


def derive_pressing_group_key(row: Any) -> str:
    """Group by Discogs pressing when known; else canonical artist + catalog."""
    if bool(row.get("job_lot")) and not str(row.get("pressing_override") or "").strip():
        return ""
    discogs = row.get("discogs_release_id")
    try:
        if discogs is not None and str(discogs).strip() not in {"", "nan", "None"}:
            return f"D{int(float(discogs))}"
    except (TypeError, ValueError):
        pass
    token = str(row.get("pressing_token") or "").strip()
    if not token:
        return ""
    artist = _identity_module().canonical_artist_key(
        str(row.get("artist_display") or "")
    )
    media = str(row.get("media_display") or "").strip().upper()
    return "|".join(part for part in (artist, media, token) if part)


def derive_pressing_token(
    *,
    override: Any,
    catalog_number: Any,
    title: Any,
) -> str:
    """Resolve a catalog token; never mint one from a title fragment.

    Discogs imports stay inside this function so Streamlit can load this
    module while ``app.collector_review`` is still executing as ``__main__``.
    """
    catalog_token, fold_catalog, _junk = _catalog_helpers()
    token = catalog_token(
        catalog_number=clean_text(override) or clean_text(catalog_number) or None,
        title=clean_text(title) or None,
    )
    return fold_catalog(token) if token else ""


def derive_sale_type(
    *,
    manual_value: Any,
    title: Any,
    starting_price: Any,
    bid_count: Any,
    buyout_price: Any,
    stored_format: Any = None,
) -> str:
    """Classify the commercial sale format."""
    manual = clean_text(
        manual_value
    ).upper()

    if manual:
        return manual

    stored = clean_text(
        stored_format
    ).upper().replace("-", "_").replace(" ", "_")

    if stored and stored not in {
        "UNKNOWN",
        "UNSPECIFIED",
        "NONE",
    }:
        return stored

    normalized_title = clean_text(
        title
    ).lower()

    bids = safe_int(
        bid_count
    ) or 0

    starting = safe_float(
        starting_price
    )

    buyout = safe_float(
        buyout_price
    )

    if re.search(
        r"\bobo\b|best offer|or best offer",
        normalized_title,
    ):
        return "FIXED_PRICE_OBO"

    if bids > 0 or starting is not None:
        return "AUCTION"

    if buyout is not None:
        return "FIXED_PRICE"

    return "UNKNOWN"

def _recorded_bid_count(frame: pd.DataFrame) -> pd.Series:
    if "bid_count" in frame.columns:
        return pd.to_numeric(frame["bid_count"], errors="coerce")
    if "bid_count_display" in frame.columns:
        return pd.to_numeric(frame["bid_count_display"], errors="coerce")
    return pd.Series(pd.NA, index=frame.index, dtype="Float64")


def _offer_group_key(frame: pd.DataFrame) -> pd.Series:
    """Same seller and pressing. A blank pressing does not glue rows together."""
    group_name = (
        "pressing_group_key"
        if "pressing_group_key" in frame.columns
        else "pressing_token"
    )
    tokens = (
        frame[group_name].map(clean_text)
        if group_name in frame.columns
        else pd.Series("", index=frame.index)
    )
    sellers = (
        frame["seller"].map(clean_text)
        if "seller" in frame.columns
        else pd.Series("", index=frame.index)
    )
    return sellers.str.casefold() + "\n" + tokens


def omit_no_bid_auctions(frame: pd.DataFrame) -> pd.DataFrame:
    """A recorded 0 bids is not a sale.

    A blank bid count is a fixed-price purchase or an unknown auction, so it
    stays. Relists with 0 bids still count: Cycles is how many times that
    seller offered the pressing, and Days to sell runs from the first no-bid
    offer that opened before the sale closed.
    """
    if frame.empty or "sale_type_display" not in frame.columns:
        return frame
    bids = _recorded_bid_count(frame)
    no_bid = bids.eq(0)
    held = int(no_bid.sum())
    offer_keys = _offer_group_key(frame)
    tokens = offer_keys.map(lambda key: key.split("\n", 1)[-1])
    cycles = pd.Series(pd.NA, index=frame.index, dtype="Int64")
    days = pd.Series(pd.NA, index=frame.index, dtype="Int64")
    if held and bool(tokens.ne("").any()):
        opened = pd.to_datetime(
            frame["opening_display"] if "opening_display" in frame.columns else None,
            utc=True,
            errors="coerce",
        )
        closed = pd.to_datetime(
            frame["closing_display"] if "closing_display" in frame.columns else None,
            utc=True,
            errors="coerce",
        )
        work = pd.DataFrame(
            {
                "token": offer_keys,
                "no_bid": no_bid,
                "opened": opened,
                "closed": closed,
            },
            index=frame.index,
        )
        work = work.loc[~work["token"].str.endswith("\n")]
        for _token, group in work.groupby("token", sort=False):
            failed_rows = group.loc[group["no_bid"]]
            if failed_rows.empty:
                continue
            cycle_count = int(len(group))
            failed_opens = failed_rows["opened"]
            for idx, row in group.iterrows():
                if bool(row["no_bid"]):
                    continue
                cycles.loc[idx] = cycle_count
                end = row["closed"]
                if pd.isna(end):
                    continue
                earlier = failed_opens[failed_opens.notna() & (failed_opens <= end)]
                if earlier.empty:
                    continue
                start = earlier.min()
                own_open = row["opened"]
                if pd.notna(own_open) and own_open <= end:
                    start = min(start, own_open)
                days.loc[idx] = int((end - start).total_seconds() // 86400)
    frame = frame.copy()
    frame["no_bid_auction"] = no_bid.to_numpy()
    frame["listing_cycles"] = cycles.astype("Int64")
    frame["days_to_sell"] = days.astype("Int64")
    frame["held_out_auctions"] = held
    return frame


def sales_without_no_bid_auctions(frame: pd.DataFrame) -> pd.DataFrame:
    """Listings that count as sales. An auction needs at least one bid."""
    if frame.empty or "no_bid_auction" not in frame.columns:
        return frame
    kept = frame.loc[~frame["no_bid_auction"].fillna(False).astype(bool)].copy()
    return kept.reset_index(drop=True)


def no_bid_auction_rows(frame: pd.DataFrame) -> pd.DataFrame:
    """0-bid offers with no sale yet. A chain that sold is that sale's history.

    One row per seller and pressing. A fixed-price purchase is not in this
    pile, because a purchase does not record 0 bids.
    """
    if frame.empty or "no_bid_auction" not in frame.columns:
        return frame.iloc[0:0].copy()
    held = frame.loc[frame["no_bid_auction"].fillna(False).astype(bool)].copy()
    if held.empty:
        return held.reset_index(drop=True)
    offer_keys = _offer_group_key(frame)
    sale_keys = set(
        offer_keys.loc[~frame["no_bid_auction"].fillna(False).astype(bool)]
    )
    sale_keys.discard("\n")
    held_keys = offer_keys.loc[held.index]
    unsold_chain = ~held_keys.isin(sale_keys) | held_keys.str.endswith("\n")
    held = held.loc[unsold_chain].copy()
    if held.empty:
        return held.reset_index(drop=True)
    held_keys = held_keys.loc[held.index]
    grouped = held_keys.ne("") & ~held_keys.str.endswith("\n")
    if not bool(grouped.any()):
        return held.reset_index(drop=True)
    closed = pd.to_datetime(
        held["closing_display"] if "closing_display" in held.columns else None,
        utc=True,
        errors="coerce",
    )
    keep_indexes: list[Any] = list(held.index[~grouped])
    for _key, group in held.loc[grouped].groupby(held_keys.loc[grouped], sort=False):
        order = closed.loc[group.index]
        latest = order.idxmax() if order.notna().any() else group.index[-1]
        keep_indexes.append(latest)
        if "listing_cycles" in held.columns:
            held.loc[latest, "listing_cycles"] = int(len(group))
    return held.loc[keep_indexes].reset_index(drop=True)


def format_chart_bucket(media_display: Any, job_lot: bool = False) -> str:
    """Bucket a listing into the formats the review chart compares."""
    media = clean_text(media_display)
    if media in BULK_LOT_MEDIA:
        return BULK_LOT_MEDIA[media]
    if job_lot or media == "BULK_LOT":
        return "Bulk lot"
    if media_matches_group(media_display, MEDIA_GROUP_SEVEN):
        return '7"'
    if media_matches_group(media_display, MEDIA_GROUP_LP):
        return "LP"
    if media_matches_group(media_display, MEDIA_GROUP_CD):
        return "CD"
    if media_matches_group(media_display, MEDIA_GROUP_CASSETTE):
        return "Cassette"
    return "Other"


def _lot_money_label(amount: float, currency: str) -> str:
    """The amount as the sale wrote it, for the chart hover."""
    code = clean_text(currency).upper()
    symbol = {"JPY": "¥", "USD": "$", "GBP": "£", "EUR": "€"}.get(code, "")
    if code == "JPY":
        shown = f"{amount:,.0f}"
    else:
        shown = f"{amount:,.2f}"
    if symbol:
        return f"{symbol}{shown}"
    if code:
        return f"{shown} {code}"
    return shown


def lot_sale_points(
    frame: pd.DataFrame,
    *,
    usd_to_jpy: float | None = None,
) -> pd.DataFrame:
    """One sold pile, placed in yen, with the sale's own price kept for the hover.

    The chart axis is yen so a dollar pile and a yen pile share one picture.
    A dollar or other sale is placed only when usd_to_jpy is a real rate.
    The hover still shows the price in the sale's currency, and in USD when
    that amount is already stored. A lot with no count stays off the chart.
    """
    columns = [
        "Lot type",
        "Pieces",
        "Yen",
        "Sold",
        "USD",
        "Title",
        "Marketplace",
        "Yen per piece",
        "Identity",
    ]
    if frame is None or frame.empty:
        return pd.DataFrame(columns=columns)
    rate = safe_float(usd_to_jpy)
    rows: list[dict[str, Any]] = []
    for _, row in frame.iterrows():
        if "no_bid_auction" in row.index and as_boolean(row.get("no_bid_auction")):
            continue
        media = clean_text(row.get("media_display"))
        job = as_boolean(row.get("job_lot")) if "job_lot" in row.index else False
        if not job and media not in BULK_LOT_MEDIA:
            continue
        pieces = safe_int(_row_value(row, "manual_disc_count"))
        if not pieces or pieces <= 0:
            pieces = safe_int(_row_value(row, "effective_disc_count"))
        if not pieces or pieces <= 0:
            continue
        price = safe_float(row.get("hammer_local"))
        if price is None or price <= 0:
            price = safe_float(row.get("final_price"))
        if price is None or price <= 0:
            continue
        kind = clean_text(row.get("lot_format")) or lot_format_name(media)
        if not kind and media.casefold().endswith("bulk lot"):
            kind = media[: -len("bulk lot")].strip()
        if not kind or kind == "Bulk":
            kind = "Bulk lot"
        currency = (
            clean_text(row.get("currency_display"))
            or clean_text(row.get("currency"))
            or "Local"
        )
        code = currency.upper()
        usd_amount = safe_float(row.get("hammer_usd"))
        if code == "USD" and (usd_amount is None or usd_amount <= 0):
            usd_amount = price
        if code == "JPY":
            yen = price
        elif usd_amount and rate:
            yen = usd_amount * rate
        else:
            continue
        rows.append(
            {
                "Lot type": kind,
                "Pieces": int(pieces),
                "Yen": round(float(yen), 2),
                "Sold": _lot_money_label(price, code),
                "USD": (
                    _lot_money_label(usd_amount, "USD")
                    if usd_amount and usd_amount > 0
                    else ""
                ),
                "Title": clean_text(row.get("title")),
                "Marketplace": (
                    clean_text(row.get("source_display"))
                    or clean_text(row.get("marketplace"))
                ),
                "Yen per piece": round(float(yen) / int(pieces), 2),
                "Identity": listing_identity(
                    row.get("marketplace"),
                    row.get("listing_id"),
                ),
            }
        )
    if not rows:
        return pd.DataFrame(columns=columns)
    return pd.DataFrame(rows, columns=columns)


def chart_point_identity(selection: Any) -> str | None:
    """The listing identity from one clicked chart point.

    Altair sends the selection as a named parameter, a list of rows, or
    a field map. The first identity wins. An empty click returns nothing.
    """
    found: list[str] = []

    def walk(value: Any) -> None:
        if isinstance(value, str):
            if ":" in value and not value.startswith("http"):
                found.append(value)
            return
        if isinstance(value, dict):
            identity = value.get("Identity")
            if isinstance(identity, str) and ":" in identity:
                found.append(identity)
                return
            if isinstance(identity, (list, tuple)):
                for item in identity:
                    walk(item)
                return
            for item in value.values():
                walk(item)
            return
        if isinstance(value, (list, tuple)):
            for item in value:
                walk(item)

    walk(selection)
    return found[0] if found else None


def auction_outcome_chart(
    sales: pd.DataFrame,
    history: pd.DataFrame,
) -> pd.DataFrame:
    """Sales versus 0-bid auctions for 7\", LP, CD, and the other formats."""
    order = (
        '7"',
        "LP",
        "CD",
        "Cassette",
        "LP bulk lot",
        "CD bulk lot",
        "EP bulk lot",
        "Cassette bulk lot",
        "Mixed bulk lot",
        "Magazine bulk lot",
        "Bulk lot",
        "Other",
    )
    sales_counts = _format_bucket_counts(sales)
    history_counts = _format_bucket_counts(history)
    present = [
        name
        for name in order
        if int(sales_counts.get(name, 0)) or int(history_counts.get(name, 0))
    ]
    return pd.DataFrame(
        {
            "Format": present,
            "Sales": [int(sales_counts.get(name, 0)) for name in present],
            "0-bid auctions": [int(history_counts.get(name, 0)) for name in present],
        }
    )


def _format_bucket_counts(frame: pd.DataFrame) -> pd.Series:
    if frame is None or frame.empty:
        return pd.Series(dtype="int64")
    media = (
        frame["media_display"]
        if "media_display" in frame.columns
        else pd.Series("", index=frame.index)
    )
    lots = (
        frame["job_lot"].fillna(False)
        if "job_lot" in frame.columns
        else pd.Series(False, index=frame.index)
    )
    buckets = [
        format_chart_bucket(value, job_lot=bool(lot))
        for value, lot in zip(media, lots, strict=True)
    ]
    return pd.Series(buckets, dtype="object").value_counts()


def listing_identity(
    marketplace: Any,
    listing_id: Any,
) -> str:
    """Return a stable marketplace/listing identity."""
    return (
        f"{clean_text(marketplace).lower()}:"
        f"{clean_text(listing_id)}"
    )


def grid_row_identity(row: Any) -> str | None:
    """Read the listing identity from an AG Grid selected row."""
    if row is None:
        return None
    mapping = row
    if not isinstance(mapping, dict):
        try:
            mapping = dict(mapping)
        except (TypeError, ValueError):
            return None
    value = clean_text(mapping.get("__identity"))
    if value and ":" in value:
        return value
    marketplace = mapping.get("Marketplace", mapping.get("marketplace"))
    listing_id = mapping.get("Listing ID", mapping.get("listing_id"))
    identity = listing_identity(marketplace, listing_id)
    if identity in {"", ":"}:
        return None
    return identity


def _aggrid_event_data(response: Any) -> dict[str, Any] | None:
    """Return the AG Grid event payload, if this response has one."""
    event_data = getattr(response, "event_data", None)
    if event_data is None and isinstance(response, dict):
        event_data = response.get("event_data")
    if isinstance(event_data, dict):
        return event_data
    return None


def _event_row_identity(event_data: dict[str, Any]) -> str | None:
    """Read the clicked row from event data, including the row id."""
    payload = event_data.get("data")
    if not isinstance(payload, dict):
        node = event_data.get("node")
        if isinstance(node, dict):
            nested = node.get("data")
            if isinstance(nested, dict):
                payload = nested
            else:
                node_id = clean_text(node.get("id"))
                if ":" in node_id:
                    return node_id
                payload = None
    if not isinstance(payload, dict):
        return None
    return grid_row_identity(payload)


def _aggrid_selection_ids(response: Any) -> list[str]:
    """Row ids from AG Grid selection state (getRowId = listing identity)."""
    raw = getattr(response, "selected_rows_id", None)
    if raw is None and isinstance(response, dict):
        raw = response.get("selected_rows_id")
    if isinstance(raw, dict):
        raw = (
            raw.get("ids")
            or raw.get("rowIds")
            or raw.get("toggledNodes")
            or raw.get("rowSelection")
        )
    if raw is None:
        return []
    if isinstance(raw, str):
        value = clean_text(raw)
        return [value] if value else []
    if not isinstance(raw, (list, tuple)):
        return []
    return [value for value in (clean_text(item) for item in raw) if value]


def _grid_click_identity(response: Any) -> str | None:
    """Identity for a user click.

    Replacing row data under server_wins emits selectionChanged with
    source rowDataChanged and no selected row. That event must not
    replace the click Streamlit already stored.
    """
    event_data = _aggrid_event_data(response)
    if isinstance(event_data, dict):
        source = clean_text(event_data.get("source"))
        if source in {"rowDataChanged", "api"}:
            return None
        event_identity = _event_row_identity(event_data)
        if event_identity:
            return event_identity

    return _aggrid_selected_identity(response)


def _aggrid_selected_identity(response: Any) -> str | None:
    """Extract one stable identity from an AG Grid response."""
    event_data = _aggrid_event_data(response)
    if isinstance(event_data, dict):
        event_identity = _event_row_identity(event_data)
        if event_identity:
            return event_identity

    for identity in _aggrid_selection_ids(response):
        if ":" in identity:
            return identity

    selected_rows = getattr(response, "selected_rows", None)
    if selected_rows is None and isinstance(response, dict):
        selected_rows = response.get("selected_rows")

    if selected_rows is None:
        return None

    if isinstance(selected_rows, pd.DataFrame):
        if selected_rows.empty:
            return None
        return grid_row_identity(selected_rows.iloc[0])

    if isinstance(selected_rows, dict):
        return grid_row_identity(selected_rows)

    if isinstance(selected_rows, (list, tuple)):
        if not selected_rows:
            return None
        return grid_row_identity(selected_rows[0])

    try:
        selected_frame = pd.DataFrame(selected_rows)
    except (TypeError, ValueError):
        return None

    if selected_frame.empty:
        return None
    return grid_row_identity(selected_frame.iloc[0])


def listing_option_label(
    *,
    marketplace: Any,
    listing_id: Any,
    seller: Any,
    title: Any,
    title_limit: int = 96,
) -> str:
    """Return a concise searchable listing label."""
    clean_title = clean_text(
        title
    )
    clean_seller = clean_text(
        seller
    )

    if (
        title_limit > 1
        and len(clean_title) > title_limit
    ):
        clean_title = (
            clean_title[
                : title_limit - 1
            ].rstrip()
            + "…"
        )

    parts = [
        clean_text(
            marketplace
        ).upper()
        or "UNKNOWN",
        clean_text(
            listing_id
        )
        or "missing ID",
    ]

    if clean_seller:
        parts.append(
            clean_seller
        )

    if clean_title:
        parts.append(
            clean_title
        )

    return " · ".join(
        parts
    )
