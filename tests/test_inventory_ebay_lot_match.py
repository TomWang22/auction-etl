"""Match empty inventory log stubs to eBay/Buyee owned_copy bulk-lot bills."""

from __future__ import annotations

from auction_etl.services.collection_shelf import (
    inventory_catalog_keys,
    inventory_title_keys,
    match_shop_owned_to_empty_log_stubs,
)


def test_inventory_title_keys_find_life_and_polydor_phrases() -> None:
    keys = inventory_title_keys(
        '1975 樂風 Chinese Record【Teresa Teng 鄧麗君】千言萬語 *彩雲飛* 電影原聲帶插曲'
    )
    assert "千言萬語" in keys
    assert "彩雲飛" in keys


def test_match_ricky_bulk_lot_lines_to_log_stubs() -> None:
    shop = [
        {
            "source": "ebay",
            "external_id": "226746161592",
            "title": "1975 樂風 Chinese Record【Teresa Teng】千言萬語 *彩雲飛* 12\" LP",
            "paid_amount": "19.99",
        },
        {
            "source": "ebay",
            "external_id": "226728560310",
            "title": "1981 Polydor 島國之情歌 第七集 假如我是真的 12\" LP",
            "paid_amount": "123.51",
        },
        {
            "source": "ebay",
            "external_id": "orphan",
            "title": "Some unrelated jazz LP",
            "paid_amount": "10",
        },
    ]
    logs = [
        {
            "listing_id": "log:lflp349::",
            "cat": "LFLP 349",
            "title": "LFLP: 電影「彩雲飛」原聲帶插曲 - 千言萬語 LFLP 349 Singapore",
        },
        {
            "listing_id": "log:2488829::",
            "cat": "2488 829",
            "title": "Polydor 假如我是真的 MRM 1008, 2488 829, 第七集 Hong Kong",
        },
        {
            "listing_id": "log:other::",
            "cat": "X",
            "title": "Unrelated inventory row",
        },
    ]
    pairs = match_shop_owned_to_empty_log_stubs(shop, logs)
    assert len(pairs) == 2
    by_shop = {shop_row["external_id"]: log_row["listing_id"] for shop_row, log_row, _ in pairs}
    assert by_shop["226746161592"] == "log:lflp349::"
    assert by_shop["226728560310"] == "log:2488829::"


def test_match_by_mrm_catalog_when_titles_differ() -> None:
    shop = [
        {
            "source": "ebay",
            "layer": "owned",
            "external_id": "335878825166",
            "cat": "MRM-1004",
            "title": "TERESA TENG LOVE IN HONG KONG POLYDOR MRM1004 Hong Kong INSERT",
        }
    ]
    logs = [
        {
            "listing_id": "log:2488656::",
            "cat": "2488 656",
            "title": "polydor MRM 1004, 2488 656, 第四集 香港之戀 (with insert)",
        }
    ]
    assert "MRM1004" in inventory_catalog_keys("MRM 1004", logs[0]["title"])
    pairs = match_shop_owned_to_empty_log_stubs(shop, logs)
    assert len(pairs) == 1
    assert pairs[0][1]["listing_id"] == "log:2488656::"
    assert pairs[0][2] >= 10


def test_match_buyee_vol7_despite_spacing() -> None:
    shop = [
        {
            "source": "buyee",
            "external_id": "h1230354706",
            "title": "TERESA TENG GREATEST HITSVOL.7/鄧麗君暢銷歌曲第七集",
        }
    ]
    logs = [
        {
            "listing_id": "log:lflp712::",
            "cat": "LFLP-712",
            "title": "LFLP: Greatest Hits Vol. 7 = 暢銷歌曲 第七集 LFLP-712 Singapore",
        }
    ]
    pairs = match_shop_owned_to_empty_log_stubs(shop, logs)
    assert len(pairs) == 1
    assert pairs[0][1]["listing_id"] == "log:lflp712::"


def test_match_prefers_with_insert_twin_for_shared_catalog() -> None:
    shop = [
        {
            "source": "ebay",
            "external_id": "236071374436",
            "title": "TERESA TENG Concert Live Sound Collection 2664475 Hong Kong",
        }
    ]
    logs = [
        {
            "listing_id": "log:polydor2664475hongkongnoinsert2xgatefold::",
            "cat": "2664475",
            "title": "Polydor 鄧麗君演唱會 2664475 Hong Kong (no insert 2x gatefold)",
        },
        {
            "listing_id": "log:polydor2664475hongkongwithinsert2xgatefold::",
            "cat": "2664475",
            "title": "Polydor 鄧麗君演唱會 2664475 Hong Kong (with insert 2x gatefold)",
        },
    ]
    pairs = match_shop_owned_to_empty_log_stubs(shop, logs)
    assert len(pairs) == 1
    assert pairs[0][1]["listing_id"].endswith("withinsert2xgatefold::")


def test_match_perfect_24_ebay_to_log_stub_by_title_alias() -> None:
    shop = [
        {
            "source": "ebay",
            "external_id": "235968499710",
            "cat": "MR-994950",
            "title": "TERESA TENG Perfect 24 POLYDOR MR994950 Japan GATEFOLD VINYL LP",
        }
    ]
    logs = [
        {
            "listing_id": "log:polydorperfect242lpgatefold::",
            "cat": None,
            "title": "polydor perfect 24 (2lp gatefold)",
        },
        {
            "listing_id": "log:polydorperfect242lpgatefold:::2",
            "cat": None,
            "title": "polydor perfect 24 (2lp gatefold)",
        },
    ]
    pairs = match_shop_owned_to_empty_log_stubs(shop, logs)
    assert len(pairs) == 1
    assert pairs[0][1]["listing_id"] == "log:polydorperfect242lpgatefold::"


def test_match_enka_message_buyee_to_log_stub_by_title_alias() -> None:
    shop = [
        {
            "source": "buyee",
            "external_id": "m1233352030",
            "title": "テレサ・テン（〓麗君） / 演歌のメッセージ国内盤 (帯付)",
        }
    ]
    logs = [
        {
            "listing_id": "log:polydorenkanomessagecompletewtihinsertandobi::",
            "cat": None,
            "title": "Polydor: enka no message (complete wtih insert and obi)",
        }
    ]
    pairs = match_shop_owned_to_empty_log_stubs(shop, logs)
    assert len(pairs) == 1
    assert pairs[0][1]["listing_id"].endswith("enkanomessagecompletewtihinsertandobi::")


def test_empty_inventory_suffix_twins_to_drop_keeps_base() -> None:
    from auction_etl.services.collection_shelf import empty_inventory_suffix_twins_to_drop

    drop = empty_inventory_suffix_twins_to_drop(
        [
            {"listing_id": "log:mr3067::", "paid": False},
            {"listing_id": "log:mr3067:::2", "paid": False},
            {"listing_id": "log:8171311::", "paid": True},
            {"listing_id": "log:8171311:::2", "paid": False},
            {"listing_id": "log:awk014::", "paid": False},
        ]
    )
    assert set(drop) == {"log:mr3067:::2", "log:8171311:::2"}


def test_inventory_alias_catalog_for_perfect_24_and_enka() -> None:
    from auction_etl.services.collection_shelf import inventory_alias_catalog

    assert inventory_alias_catalog("polydor perfect 24 (2lp gatefold)") == (
        "MR9949/50",
        "LP",
    )
    assert inventory_alias_catalog(
        "Polydor: enka no message (complete wtih insert and obi)"
    ) == ("28MX 1004", "LP")


def test_inventory_alias_yeu_jow_volume_and_polystar_7() -> None:
    from auction_etl.services.collection_shelf import inventory_alias_catalog

    assert inventory_alias_catalog("Yeu Jow Record: 鄧麗君之歌第二集 9成新") == (
        "AWK-006",
        "LP",
    )
    assert inventory_alias_catalog("鄧麗君之歌第三集") == ("AWK-007", "LP")
    assert inventory_alias_catalog("鄧麗君之歌第五集") == ("AWK-011", "LP")
    assert inventory_alias_catalog("寶麗星7號") == ("2475 548", "LP")


def test_pick_pressing_uses_mrm_in_title_when_printed_cat_is_2488() -> None:
    from types import SimpleNamespace

    from auction_etl.services.collection_shelf import _pick_pressing_for_inventory_row

    by_fold = {
        "MRM1004": (
            SimpleNamespace(
                pressing_id=415,
                catalog_number="MRM 1004",
                album_title="香港之戀",
            ),
        ),
        "MRM1002": (
            SimpleNamespace(
                pressing_id=178,
                catalog_number="MRM-1002",
                album_title="島國之情歌 第二集",
            ),
            SimpleNamespace(
                pressing_id=1009,
                catalog_number="MRM 1002",
                album_title="今夜想起你 / 淚的小雨",
            ),
        ),
    }
    picked = _pick_pressing_for_inventory_row(
        title="polydor MRM 1004, 2488 656, 第四集 香港之戀 (with insert)",
        catalog_number="2488 656",
        listing_id="log:2488656::",
        by_fold=by_fold,
    )
    assert picked is not None
    assert picked.pressing_id == 415

    mrm1002 = _pick_pressing_for_inventory_row(
        title="polydor 今夜想起你 / 淚的小雨 MRM 1002, 第二集 (with insert and poster)",
        catalog_number="MRM-1002",
        listing_id="log:mrm1002::",
        by_fold=by_fold,
    )
    assert mrm1002 is not None
    assert mrm1002.pressing_id == 1009


def test_parse_logged_table_skips_unpaid_duplicate_stub() -> None:
    from auction_etl.services.collection_import import parse_logged_table

    rows = parse_logged_table(
        "Where,Catalog,Title,Paid,Currency,Date\n"
        "log,,polydor perfect 24 (2lp gatefold),,,\n"
        "log,,polydor perfect 24 (2lp gatefold),,,\n"
    )
    assert len(rows) == 1
    assert rows[0].external_id == "log:polydorperfect242lpgatefold::"
