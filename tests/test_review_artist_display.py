"""Review artist display coalesces effective_artist, title search, and tracked aliases."""

from __future__ import annotations

from auction_etl.services.review_listings import _display_artist_for_row
from auction_etl.web_api.routes.analytics import _collapse_artist_names


def test_display_artist_from_title_teresa() -> None:
    assert (
        _display_artist_for_row(
            title="テレサ・テン Yoru No Jyokyaku LP",
            artist="",
            tracked_names=("Teresa Teng", "Anita Mui", "Momoe Yamaguchi"),
        )
        == "Teresa Teng"
    )


def test_display_artist_prefers_stored_effective() -> None:
    assert (
        _display_artist_for_row(
            title="random title",
            artist="鄧麗君",
            tracked_names=("Teresa Teng",),
        )
        == "Teresa Teng"
    )


def test_display_artist_tracked_fallback_momoe() -> None:
    assert (
        _display_artist_for_row(
            title="山口百恵 ベスト CD",
            artist="",
            tracked_names=("Teresa Teng", "Anita Mui", "Momoe Yamaguchi"),
        )
        == "Momoe Yamaguchi"
    )


def test_display_artist_rejects_unrelated_yamaguchi() -> None:
    assert (
        _display_artist_for_row(
            title="Goro Yamaguchi flute recital LP",
            artist="",
            tracked_names=("Momoe Yamaguchi",),
        )
        == ""
    )


def test_collapse_artist_names_tracked_aliases() -> None:
    collapsed = _collapse_artist_names(
        [
            "Teresa Teng",
            "テレサ・テン",
            "鄧麗君",
            "Teresa Teng / テレサ・テン",
            "Anita Mui",
            "梅艷芳",
            "Momoe Yamaguchi",
            "山口百恵",
        ]
    )
    assert collapsed == ["Anita Mui", "Momoe Yamaguchi", "Teresa Teng"]


def test_display_media_lot_from_title_cd() -> None:
    from auction_etl.services.review_listings import _display_media_for_row

    assert (
        _display_media_for_row(
            {
                "title": "Teresa Teng CD まとめ 10枚",
                "media_type": "",
                "bulk_lot": True,
            }
        )
        == "CD_BULK_LOT"
    )


def test_display_media_lot_from_title_magazine() -> None:
    from auction_etl.services.review_listings import _display_media_for_row

    assert (
        _display_media_for_row(
            {
                "title": "山口百恵 雑誌切り抜き１８枚",
                "media_type": "",
                "bulk_lot": True,
            }
        )
        == "MAGAZINE_BULK_LOT"
    )
