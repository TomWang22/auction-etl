#!/usr/bin/env python3
"""Export My collection purchase tallies with item/shipping/tax/fees in USD.

Reads owned_copy ∪ auction_collector purchased marks plus collection_bill lines
(same cost schema as My collection) and writes output/purchase-tallies/.
"""

from __future__ import annotations

import argparse
import json
import re
from difflib import SequenceMatcher
from pathlib import Path

from sqlalchemy import text

from auction_etl.database.session import engine
from auction_etl.services.collection_spend import (
    enrich_spend_rows,
    load_shelf_spend_rows,
    marketplace_cost_rollups as _marketplace_cost_rollups,
    ser as _ser,
)

DEFAULT_ACCOUNT = "5e73893d-57f1-51be-941c-bee6885d8955"


def _norm_title(title: str | None) -> str:
    text_value = re.sub(
        r"^Cancel editing note\s*[-–—:]\s*",
        "",
        title or "",
        flags=re.IGNORECASE,
    )
    text_value = re.sub(r"^Gripsweat\s*-\s*", "", text_value, flags=re.IGNORECASE)
    return re.sub(r"\s+", " ", text_value).strip().casefold()[:80]


def _load_shelf(account_id: str) -> tuple[list[dict], list[dict]]:
    rows = load_shelf_spend_rows(engine, account_id)
    with engine.connect() as connection:
        gripsweat = list(
            connection.execute(
                text(
                    """
                    select
                      col.listing_id::text as listing_id,
                      a.title,
                      a.seller,
                      col.manual_purchase_price::numeric as paid_amount,
                      col.manual_purchase_date as paid_on
                    from warehouse.auction_collector col
                    left join warehouse.auction a
                      on a.marketplace = col.marketplace
                     and a.listing_id = col.listing_id
                    where col.account_id = cast(:a as uuid)
                      and lower(col.marketplace::text) = 'gripsweat'
                      and col.manual_purchased
                    order by col.manual_purchase_date nulls last
                    """
                ),
                {"a": account_id},
            ).mappings()
        )
    return rows, [dict(row) for row in gripsweat]


def _enrich_costs(rows: list[dict]) -> list[dict]:
    return enrich_spend_rows(rows)


def _dedupe_ebay(ebay: list[dict]) -> tuple[list[dict], list[dict]]:
    items = [
        row
        for row in ebay
        if (row.get("listing_id") or "").isdigit() and len(row["listing_id"]) >= 12
    ]
    orders = [row for row in ebay if "-" in (row.get("listing_id") or "")]
    used: set[str] = set()
    pairs: list[dict] = []
    for order in orders:
        order_title = _norm_title(str(order.get("title") or ""))
        best = None
        best_score = 0.0
        for item in items:
            if item["listing_id"] in used:
                continue
            if (item.get("paid_on") or "") != (order.get("paid_on") or ""):
                continue
            item_title = _norm_title(str(item.get("title") or ""))
            score = SequenceMatcher(None, order_title, item_title).ratio()
            if order_title[:30] and order_title[:30] in item_title:
                score = max(score, 0.92)
            if score > best_score:
                best_score = score
                best = item
        if best is not None and best_score >= 0.72:
            used.add(best["listing_id"])
            pairs.append(
                {
                    "order_id": order["listing_id"],
                    "item_id": best["listing_id"],
                    "score": round(best_score, 3),
                }
            )
    unique: list[dict] = []
    for item in items:
        unique.append(
            {
                **item,
                "id_shape": "item_id",
                "canonical": True,
                "also_seen_as_order_id": next(
                    (
                        pair["order_id"]
                        for pair in pairs
                        if pair["item_id"] == item["listing_id"]
                    ),
                    None,
                ),
            }
        )
    pair_orders = {pair["order_id"] for pair in pairs}
    for order in orders:
        if order["listing_id"] in pair_orders:
            continue
        unique.append(
            {
                **order,
                "id_shape": "order_id_shaped",
                "canonical": True,
                "note": "order_id_shaped_only_no_item_row",
            }
        )
    unique.sort(key=lambda row: (row.get("paid_on") or "", row.get("listing_id") or ""))
    return unique, pairs


def _slim(rows: list[dict], source: str) -> list[dict]:
    keys = (
        "listing_id",
        "paid_on",
        "seller",
        "catalog_number",
        "title",
        "layer",
        "currency",
        "charge_currency",
        "item_amount",
        "shipping_amount",
        "shipping_domestic",
        "shipping_international",
        "tax_amount",
        "tax_sales",
        "tax_customs",
        "fee_amount",
        "fee_plan",
        "fee_service",
        "fee_clearance",
        "purchase_total",
        "item_amount_usd",
        "shipping_amount_usd",
        "shipping_domestic_usd",
        "shipping_international_usd",
        "tax_amount_usd",
        "tax_sales_usd",
        "tax_customs_usd",
        "fee_amount_usd",
        "fee_plan_usd",
        "fee_service_usd",
        "fee_clearance_usd",
        "purchase_total_usd",
        "usd_rate",
        "usd_rate_source",
        "charge_usd_rate",
        "charge_usd_rate_source",
        "external_order_id",
        "package_grand_total",
    )
    out: list[dict] = []
    for row in sorted(
        rows, key=lambda item: (item.get("paid_on") or "", item.get("listing_id") or "")
    ):
        slim = {"source": source}
        for key in keys:
            if key in row:
                slim[key] = row.get(key)
        # Compat alias used by older tallies.
        slim["paid_amount"] = row.get("item_amount") or row.get("paid_amount")
        out.append(slim)
    return out


def export_purchase_tallies(
    *,
    account_id: str = DEFAULT_ACCOUNT,
    out_dir: Path | None = None,
) -> dict:
    out = out_dir or Path("output/purchase-tallies")
    out.mkdir(parents=True, exist_ok=True)

    shelf_rows, gripsweat_rows = _load_shelf(account_id)
    enriched = _enrich_costs(shelf_rows)
    by: dict[str, list[dict]] = {}
    for row in enriched:
        by.setdefault(str(row["marketplace"]), []).append(row)

    ebay = by.get("ebay", [])
    gift = sum(
        1
        for row in ebay
        if "12in Gift" in (row.get("title") or "") or "10亿" in (row.get("title") or "")
    )
    cancel = sum(
        1
        for row in ebay
        if str(row.get("title") or "").lower().startswith("cancel editing")
    )
    empty_seller = sum(1 for row in ebay if not str(row.get("seller") or "").strip())
    unique_ebay, pairs = _dedupe_ebay(ebay)

    gs_list: list[dict] = []
    for row in gripsweat_rows:
        payload = {key: _ser(value) for key, value in row.items()}
        title = _norm_title(str(row.get("title") or ""))
        best = None
        best_score = 0.0
        for ebay_row in ebay:
            if row.get("paid_on") and _ser(row["paid_on"]) != (ebay_row.get("paid_on") or ""):
                continue
            score = SequenceMatcher(
                None, title, _norm_title(str(ebay_row.get("title") or ""))
            ).ratio()
            if title[:28] and title[:28] in _norm_title(str(ebay_row.get("title") or "")):
                score = max(score, 0.95)
            if score > best_score:
                best_score = score
                best = ebay_row
        payload["duplicate_of_ebay_listing_id"] = (
            best["listing_id"] if best is not None and best_score >= 0.9 else None
        )
        payload["should_not_count_as_separate_purchase"] = bool(
            payload["duplicate_of_ebay_listing_id"]
        )
        gs_list.append(payload)

    ebay_costs = _marketplace_cost_rollups(unique_ebay)
    buyee_costs = _marketplace_cost_rollups(by.get("buyee", []))
    recordcity_costs = _marketplace_cost_rollups(by.get("recordcity", []))
    all_unique = unique_ebay + by.get("buyee", []) + by.get("recordcity", [])
    overall_costs = _marketplace_cost_rollups(all_unique)

    verdict = {
        "ebay_shelf_rows": len(ebay),
        "ebay_unique_after_order_item_dedupe": len(unique_ebay),
        "ebay_gift_title_rows": gift,
        "ebay_cancel_editing_prefix_rows": cancel,
        "ebay_empty_seller_rows": empty_seller,
        "buyee": len(by.get("buyee", [])),
        "recordcity": len(by.get("recordcity", [])),
        "gripsweat_marked_purchased": len(gripsweat_rows),
        "gripsweat_matching_ebay": sum(
            1 for row in gs_list if row.get("duplicate_of_ebay_listing_id")
        ),
        "purchase_history_unique_ebay_buyee_rc": (
            len(unique_ebay) + len(by.get("buyee", [])) + len(by.get("recordcity", []))
        ),
        "ebay_purchase_total_usd": ebay_costs["landed_usd"],
        "buyee_purchase_total_usd": buyee_costs["landed_usd"],
        "recordcity_purchase_total_usd": recordcity_costs["landed_usd"],
        "purchase_history_total_usd": overall_costs["landed_usd"],
        "cost_breakdown_usd": {
            "overall": overall_costs,
            "ebay": ebay_costs,
            "buyee": buyee_costs,
            "recordcity": recordcity_costs,
        },
        "notes": [
            "Costs match My collection: item + shipping (+ Buyee domestic/intl) + tax + fees.",
            "Buyee fees = plan + service + clearance. Buyee tax is mostly customs; eBay tax is sales tax.",
            "Buyee shipping splits domestic (seller→warehouse) and international (Japan→you).",
            "Non-USD amounts use printed bill USD rate when present, else Frankfurter/ECB.",
            "paid_amount is the record/item hammer; purchase_total(_usd) is the landed copy cost.",
            "Gripsweat purchased marks are not Gripsweat checkouts.",
        ],
    }
    payload = {
        "verdict": verdict,
        "ebay_unique": _slim(unique_ebay, "ebay"),
        "buyee": _slim(by.get("buyee", []), "buyee"),
        "recordcity": _slim(by.get("recordcity", []), "recordcity"),
        "gripsweat_not_real_checkout": gs_list,
        "ebay_order_item_pairs_removed": pairs,
    }
    (out / "UNIQUE-PURCHASES.json").write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    for name, rows in (
        ("ebay", ebay),
        ("ebay-unique", unique_ebay),
        ("buyee", by.get("buyee", [])),
        ("recordcity", by.get("recordcity", [])),
    ):
        (out / f"{name}.json").write_text(
            json.dumps(
                {"marketplace": name, "count": len(rows), "copies": rows},
                indent=2,
                ensure_ascii=False,
            )
            + "\n",
            encoding="utf-8",
        )
        lines = [
            "listing_id\tseller\tpaid_on\tcurrency\titem\t"
            "shipping\tship_domestic\tship_intl\t"
            "tax\ttax_sales\ttax_customs\t"
            "fees\tfee_plan\tfee_service\tfee_clearance\ttotal\t"
            "item_usd\tshipping_usd\tship_domestic_usd\tship_intl_usd\t"
            "tax_usd\ttax_sales_usd\ttax_customs_usd\t"
            "fees_usd\tfee_plan_usd\tfee_service_usd\tfee_clearance_usd\t"
            "total_usd\tcatalog\ttitle"
        ]
        for row in _slim(rows, name):
            lines.append(
                "\t".join(
                    str(row.get(key) or "")
                    for key in (
                        "listing_id",
                        "seller",
                        "paid_on",
                        "currency",
                        "item_amount",
                        "shipping_amount",
                        "shipping_domestic",
                        "shipping_international",
                        "tax_amount",
                        "tax_sales",
                        "tax_customs",
                        "fee_amount",
                        "fee_plan",
                        "fee_service",
                        "fee_clearance",
                        "purchase_total",
                        "item_amount_usd",
                        "shipping_amount_usd",
                        "shipping_domestic_usd",
                        "shipping_international_usd",
                        "tax_amount_usd",
                        "tax_sales_usd",
                        "tax_customs_usd",
                        "fee_amount_usd",
                        "fee_plan_usd",
                        "fee_service_usd",
                        "fee_clearance_usd",
                        "purchase_total_usd",
                        "catalog_number",
                        "title",
                    )
                )
            )
        (out / f"{name}.tsv").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (out / "summary.json").write_text(
        json.dumps(verdict, indent=2) + "\n",
        encoding="utf-8",
    )
    return verdict


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--account-id", default=DEFAULT_ACCOUNT)
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=Path("output/purchase-tallies"),
    )
    args = parser.parse_args()
    verdict = export_purchase_tallies(
        account_id=args.account_id,
        out_dir=args.out_dir,
    )
    print(json.dumps(verdict, indent=2))


if __name__ == "__main__":
    main()
