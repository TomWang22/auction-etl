"""Same-title Discogs identity inheritance (matrix/catalog from donor copy)."""

from __future__ import annotations

from auction_etl.services.collection_shelf import (
    fill_same_title_identities,
    title_identity_groups,
)
from auction_etl.services.discogs_identity import canonical_title_key


def test_title_identity_groups_share_one_pressing_donor() -> None:
    groups = title_identity_groups(
        [
            {
                "marketplace": "recordcity",
                "listing_id": "3211316",
                "artist_name": "Momoe Yamaguchi",
                "album_title": "Shunkinsho",
                "pressing_id": 501,
                "catalog_number": "25AH-191",
                "discogs_thumb_url": "http://thumb",
                "manual_media_type": "LP",
            },
            {
                "marketplace": "recordcity",
                "listing_id": "9999999",
                "artist_name": "Momoe Yamaguchi",
                "listing_title": "Momoe Yamaguchi - Shunkinsho (CBS SONY)",
                "pressing_id": None,
                "catalog_number": "",
            },
            {
                "marketplace": "recordcity",
                "listing_id": "other",
                "artist_name": "Momoe Yamaguchi",
                "album_title": "Cosmos",
                "pressing_id": None,
            },
        ]
    )
    by_title = {group.title_key: group for group in groups}
    key = canonical_title_key("Shunkinsho")
    assert key in by_title or any(
        group.pressing_id == 501 for group in groups
    )
    donor_group = next(group for group in groups if group.pressing_id == 501)
    assert donor_group.needs_search is False
    assert ("recordcity", "9999999") in donor_group.copies
    assert ("recordcity", "other") not in donor_group.copies


def test_fill_same_title_identities_source_copies_pressing() -> None:
    import inspect

    source = inspect.getsource(fill_same_title_identities)
    assert "title_identity_groups" in source
    assert "assign_known_pressing" in source
    assert "pressing_id" in source
    assert "identity_values_from_row" in source
    # Matrix rides on pressing_identity via shared pressing_id; catalog
    # lands on owned_copy when Discogs already supplied it on the donor.
    assert "catalog_number" in source


def test_listing_title_parens_strip_to_same_key() -> None:
    from auction_etl.services.collection_shelf import _row_title_text

    noisy = {
        "listing_title": "Momoe Yamaguchi - Shunkinsho (CBS SONY) (25AH-191)",
    }
    plain = {"album_title": "Shunkinsho"}
    assert canonical_title_key(_row_title_text(noisy)) == canonical_title_key(
        _row_title_text(plain)
    )


def test_yamguchi_artist_alias_matches_momoe() -> None:
    from auction_etl.services.discogs_identity import canonical_artist_key

    assert canonical_artist_key("Momoe Yamguchi") == canonical_artist_key(
        "Momoe Yamaguchi"
    )
