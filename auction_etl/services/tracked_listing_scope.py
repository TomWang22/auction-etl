"""Keep operator surfaces on the artists this account actually tracks."""

from __future__ import annotations

import re
import uuid
from functools import lru_cache
from typing import Any, Sequence

from sqlalchemy import inspect, text
from sqlalchemy.engine import Connection, Engine

from auction_etl.services.discogs_identity import (
    _ARTIST_ALIASES,
    _ARTIST_EQUIVALENCE_GROUPS,
    artist_overlaps,
    canonical_artist_key,
)


def _optional_listing_text(value: object) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text or text.casefold() in {"nan", "none", "<na>", "nat"}:
        return None
    return text


def _account_uuid(value: uuid.UUID | str) -> uuid.UUID:
    if isinstance(value, uuid.UUID):
        return value
    try:
        return uuid.UUID(str(value))
    except (TypeError, ValueError, AttributeError) as exc:
        raise ValueError(f"Invalid UUID: {value!r}") from exc


def enabled_tracked_artist_names(
    bind: Engine | Connection,
    *,
    account_id: uuid.UUID | str | None = None,
) -> tuple[str, ...]:
    """Enabled tracked-artist names, or empty when tracking is not configured."""

    def fetch(connection: Connection) -> tuple[str, ...]:
        try:
            if not inspect(connection).has_table(
                "tracked_artist",
                schema="account",
            ):
                return ()
        except Exception:
            return ()
        sql = """
            SELECT DISTINCT name
            FROM account.tracked_artist
            WHERE COALESCE(enabled, true) IS TRUE
              AND NULLIF(BTRIM(name), '') IS NOT NULL
        """
        params: dict[str, Any] = {}
        if account_id is not None:
            sql += " AND account_id = :account_id"
            params["account_id"] = _account_uuid(account_id)
        sql += " ORDER BY name"
        return tuple(
            str(row[0]).strip()
            for row in connection.execute(text(sql), params)
            if row[0] and str(row[0]).strip()
        )

    if isinstance(bind, Engine):
        with bind.connect() as connection:
            return fetch(connection)
    return fetch(bind)


def _seller_says_not_this_artist(blob: str, names: Sequence[str]) -> bool:
    """True when the seller wrote ``not Teresa Teng`` for a tracked name."""
    for name in names:
        folded = str(name or "").strip().casefold()
        if not folded:
            continue
        if re.search(rf"\bnot\s+{re.escape(folded)}\b", blob):
            return True
    return False


@lru_cache(maxsize=16)
def _tracked_presence_needles(
    names: tuple[str, ...],
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Cheap contains-needles for tracked artists (casefold + script-exact)."""

    casefold_needles: set[str] = set()
    exact_needles: set[str] = set()
    tracked_keys = {
        canonical_artist_key(name) for name in names if canonical_artist_key(name)
    }
    for name in names:
        casefold_needles.add(name.casefold())
        for part in name.split():
            if part.isascii() and part.isalpha() and len(part) >= 4:
                casefold_needles.add(part.casefold())
        if any(ord(char) > 127 for char in name):
            exact_needles.add(name)
    for latin_names, local_names in _ARTIST_ALIASES:
        alias_keys = {
            canonical_artist_key(latin_names[0]),
            *(canonical_artist_key(local) for local in local_names),
        }
        if not (alias_keys & tracked_keys):
            continue
        for latin in latin_names:
            casefold_needles.add(latin)
        for local in local_names:
            exact_needles.add(local)
            casefold_needles.add(local.casefold())
    for group in _ARTIST_EQUIVALENCE_GROUPS:
        group_keys = {canonical_artist_key(label) for label in group}
        if not (group_keys & tracked_keys):
            continue
        for label in group:
            text = str(label).strip()
            if not text:
                continue
            casefold_needles.add(text.casefold())
            if any(ord(char) > 127 for char in text):
                exact_needles.add(text)
    return tuple(sorted(casefold_needles)), tuple(sorted(exact_needles))


def _blob_mentions_tracked(blob: str, names: tuple[str, ...]) -> bool:
    """Fast reject before the full artist_overlaps pass."""

    if not blob.strip():
        return False
    blob_cf = blob.casefold()
    casefold_needles, exact_needles = _tracked_presence_needles(names)
    if any(needle in blob_cf for needle in casefold_needles):
        return True
    return any(needle in blob for needle in exact_needles)


def listing_belongs_to_tracked_artists(
    *,
    title: object = None,
    artist: object = None,
    tracked_names: Sequence[str],
) -> bool:
    """True when the listing is one of the artists this account tracks.

    An empty tracked-name list means tracking is not configured, so the
    listing stays visible. That keeps tests and empty accounts intact.

    A shared family name is not enough: ``Goro Yamaguchi`` must not count
    as Momoe, and ``Mioko Yamaguchi`` must not either.
    """
    names = tuple(
        str(name).strip()
        for name in tracked_names
        if str(name or "").strip()
    )
    if not names:
        return True
    listing_artist = _optional_listing_text(artist)
    listing_title = _optional_listing_text(title)
    blob = f"{listing_artist or ''} {listing_title or ''}"
    # Skip the heavy overlap pass when no tracked alias appears at all.
    if not _blob_mentions_tracked(blob, names):
        return False
    if not artist_overlaps(
        listing_artist=listing_artist,
        listing_title=listing_title,
        discogs_names=names,
    ):
        return False
    blob_cf = blob.casefold()
    if _seller_says_not_this_artist(blob_cf, names):
        return False
    given_names: list[str] = []
    family_names: list[str] = []
    for name in names:
        parts = [
            part.casefold()
            for part in name.split()
            if part.isascii() and part.isalpha() and len(part) >= 3
        ]
        if len(parts) >= 2 and all(part in blob_cf for part in parts):
            return True
        if parts:
            given_names.append(parts[0])
            if len(parts) >= 2:
                family_names.append(parts[-1])
    if any(token in blob_cf for token in (*given_names, *family_names)):
        return False
    return True


def filter_rows_to_tracked_artists(
    titles: Sequence[object],
    artists: Sequence[object],
    *,
    tracked_names: Sequence[str],
) -> list[bool]:
    """Batch mask for Review cold boot — same rules, less per-row setup."""

    names = tuple(
        str(name).strip()
        for name in tracked_names
        if str(name or "").strip()
    )
    if not names:
        return [True] * len(titles)
    # Warm needle cache once for the whole frame.
    _tracked_presence_needles(names)
    return [
        listing_belongs_to_tracked_artists(
            title=title,
            artist=artist,
            tracked_names=names,
        )
        for title, artist in zip(titles, artists, strict=True)
    ]


def tracked_artist_sql_presence_clause(
    tracked_names: Sequence[str],
    *,
    title_sql: str = "r.title",
    artist_sql: str = "COALESCE(r.artist, '')",
) -> tuple[str, dict[str, str]]:
    """SQL coarse filter: title/artist must mention a tracked alias needle.

    This is a fast reject before Python ``filter_rows_to_tracked_artists``.
    Empty tracked names → always true (same as the Python helper).
    """

    names = tuple(
        str(name).strip()
        for name in tracked_names
        if str(name or "").strip()
    )
    if not names:
        return "TRUE", {}
    casefold_needles, exact_needles = _tracked_presence_needles(names)
    blob = (
        f"lower(COALESCE({title_sql}, '') || ' ' || COALESCE({artist_sql}, ''))"
    )
    parts: list[str] = []
    params: dict[str, str] = {}
    for index, needle in enumerate(casefold_needles):
        key = f"tracked_cf_{index}"
        parts.append(f"strpos({blob}, :{key}) > 0")
        params[key] = needle
    for index, needle in enumerate(exact_needles):
        key = f"tracked_ex_{index}"
        # Exact script needles (Japanese) against original title/artist text.
        parts.append(
            "strpos(COALESCE("
            f"{title_sql}, '') || ' ' || COALESCE({artist_sql}, ''), "
            f":{key}) > 0"
        )
        params[key] = needle
    if not parts:
        return "TRUE", {}
    return "(" + " OR ".join(parts) + ")", params
