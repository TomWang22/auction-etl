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
