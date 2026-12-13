"""Collection spend breakdown: item / shipping / tax / fees in USD.

Shared by My collection → Spend and tallies export so Buyee
domestic/intl/proxy fees stay aligned with the shelf.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Engine

from auction_etl.services.collection_import import (
    bill_usd_rate,
    buyee_invoice_lines,
    buyee_package_display_lines,
    buyee_package_landed_extras,
    copy_cost_currency,
    copy_costs,
    shelf_charge_amounts,
    to_usd,
)
from auction_etl.services.fx import latest_rate, rate_on


def ser(value: object) -> object:
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    return value


def dec(value: object) -> Decimal:
    if value is None or value == "":
        return Decimal("0")
    if isinstance(value, Decimal):
        return value
    return Decimal(str(value))


def optional_dec(value: object) -> Decimal | None:
    if value is None or value == "":
        return None
    return dec(value)


def usd_rate_for(
    currency: str,
    *,
    paid_on: date | None,
    billing_note: str,
    cache: dict[tuple[str, str], Decimal],
) -> tuple[Decimal, str]:
    code = (currency or "USD").strip().upper() or "USD"
    if code == "USD":
        return Decimal("1"), "identity"
    printed = bill_usd_rate(billing_note or "")
    if printed is not None and printed[0] == code:
        return printed[1], "printed_bill_usd_rate"
    day = paid_on.isoformat() if isinstance(paid_on, date) else "latest"
    key = (code, day)
    if key not in cache:
        quote = (
            rate_on(code, paid_on, "USD")
            if isinstance(paid_on, date)
            else latest_rate(code, "USD")
        )
        cache[key] = quote.rate
    return cache[key], f"Frankfurter/{day}"


def copy_cost_breakdown(row: dict[str, Any]) -> dict[str, Decimal]:
    """Same buckets as My collection: item / ship parts / tax / Buyee fees."""

    note = str(row.get("billing_note") or "")
    market = str(row.get("marketplace") or "").casefold()
    item = optional_dec(row.get("item_amount"))
    if item is None:
        item = optional_dec(row.get("paid_amount")) or Decimal("0")
    package_item = optional_dec(row.get("package_item"))
    package_shipping = optional_dec(row.get("package_shipping"))
    package_tax = optional_dec(row.get("package_tax"))

    shipping, tax, fees = shelf_charge_amounts(
        shipping_amount=row.get("shipping_amount"),
        tax_amount=row.get("tax_amount"),
        fee_amount=row.get("fee_amount"),
        billing_note=note,
    )
    costs = copy_costs(note)
    domestic = costs.get("domestic_shipping")
    international = costs.get("shipping")
    plan_fee = costs.get("plan_fee")
    service_fee = costs.get("service_fee")
    clearance = costs.get("clearance")
    customs = costs.get("customs")
    sales_tax = costs.get("tax")

    # Domestic/Intl/proxy fees are Buyee-only. eBay package_shipping must not
    # be labeled as Buyee international on every row.
    is_buyee = market == "buyee" or bool(buyee_invoice_lines(note))
    if is_buyee:
        buyee_lines = dict(
            buyee_package_display_lines(
                note,
                package_shipping=package_shipping,
                package_tax=package_tax,
                paid=item,
                package_item=package_item,
            )
        )
        domestic = buyee_lines.get("Domestic", domestic)
        international = buyee_lines.get("International", international)
        plan_fee = buyee_lines.get("Plan fee", plan_fee)
        service_fee = buyee_lines.get("Service fee", service_fee)
        clearance = buyee_lines.get("Clearance", clearance)
        customs = buyee_lines.get("Customs", customs)
        intl_extra, customs_extra = buyee_package_landed_extras(
            note,
            marketplace=market,
            paid=item,
            package_item=package_item,
            package_shipping=package_shipping,
            package_tax=package_tax,
        )
        if international is None:
            international = intl_extra
        if customs is None:
            customs = customs_extra
        shipping_total = (domestic or Decimal("0")) + (
            international or Decimal("0")
        )
        fee_total = sum(
            (
                plan_fee or Decimal("0"),
                service_fee or Decimal("0"),
                clearance or Decimal("0"),
            ),
            Decimal("0"),
        )
        tax_total = customs or Decimal("0")
        sales_tax = Decimal("0")
    else:
        shipping_total = shipping or Decimal("0")
        domestic = Decimal("0")
        international = Decimal("0")
        plan_fee = Decimal("0")
        service_fee = Decimal("0")
        clearance = Decimal("0")
        customs = Decimal("0")
        tax_total = tax if tax is not None else (sales_tax or Decimal("0"))
        sales_tax = tax_total
        fee_total = fees or Decimal("0")

    total = item + shipping_total + tax_total + fee_total
    return {
        "item": item,
        "shipping_domestic": domestic or Decimal("0"),
        "shipping_international": international or Decimal("0"),
        "shipping": shipping_total,
        "tax_sales": sales_tax or Decimal("0"),
        "tax_customs": customs or Decimal("0"),
        "tax": tax_total,
        "fee_plan": plan_fee or Decimal("0"),
        "fee_service": service_fee or Decimal("0"),
        "fee_clearance": clearance or Decimal("0"),
        "fees": fee_total,
        "total": total,
    }


def enrich_spend_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Attach USD cost buckets to shelf/bill rows."""

    rate_cache: dict[tuple[str, str], Decimal] = {}
    enriched: list[dict[str, Any]] = []
    for row in rows:
        note = str(row.get("billing_note") or "")
        breakdown = copy_cost_breakdown(row)
        item_currency = (
            str(row.get("paid_currency") or row.get("bill_currency") or "USD")
            .strip()
            .upper()
            or "USD"
        )
        charge_currency = (
            str(
                copy_cost_currency(note)
                or row.get("bill_currency")
                or item_currency
            )
            .strip()
            .upper()
            or item_currency
        )
        paid_on = row.get("paid_on")
        day = paid_on if isinstance(paid_on, date) else None
        item_rate, item_rate_source = usd_rate_for(
            item_currency,
            paid_on=day,
            billing_note=note,
            cache=rate_cache,
        )
        charge_rate, charge_rate_source = usd_rate_for(
            charge_currency,
            paid_on=day,
            billing_note=note,
            cache=rate_cache,
        )

        payload = {key: ser(value) for key, value in row.items()}
        item = breakdown["item"]
        shipping = breakdown["shipping"]
        tax = breakdown["tax"]
        fees = breakdown["fees"]
        total = breakdown["total"]
        payload.update(
            {
                "currency": item_currency,
                "charge_currency": charge_currency,
                "item_amount": ser(item),
                "shipping_amount": ser(shipping),
                "shipping_domestic": ser(breakdown["shipping_domestic"]),
                "shipping_international": ser(
                    breakdown["shipping_international"]
                ),
                "tax_amount": ser(tax),
                "tax_sales": ser(breakdown["tax_sales"]),
                "tax_customs": ser(breakdown["tax_customs"]),
                "fee_amount": ser(fees),
                "fee_plan": ser(breakdown["fee_plan"]),
                "fee_service": ser(breakdown["fee_service"]),
                "fee_clearance": ser(breakdown["fee_clearance"]),
                "purchase_total": ser(total),
                "item_amount_usd": ser(to_usd(item, item_rate)),
                "shipping_amount_usd": ser(to_usd(shipping, charge_rate)),
                "shipping_domestic_usd": ser(
                    to_usd(breakdown["shipping_domestic"], charge_rate)
                ),
                "shipping_international_usd": ser(
                    to_usd(breakdown["shipping_international"], charge_rate)
                ),
                "tax_amount_usd": ser(to_usd(tax, charge_rate)),
                "tax_sales_usd": ser(
                    to_usd(breakdown["tax_sales"], charge_rate)
                ),
                "tax_customs_usd": ser(
                    to_usd(breakdown["tax_customs"], charge_rate)
                ),
                "fee_amount_usd": ser(to_usd(fees, charge_rate)),
                "fee_plan_usd": ser(
                    to_usd(breakdown["fee_plan"], charge_rate)
                ),
                "fee_service_usd": ser(
                    to_usd(breakdown["fee_service"], charge_rate)
                ),
                "fee_clearance_usd": ser(
                    to_usd(breakdown["fee_clearance"], charge_rate)
                ),
                "purchase_total_usd": ser(
                    to_usd(item, item_rate)
                    + to_usd(shipping, charge_rate)
                    + to_usd(tax, charge_rate)
                    + to_usd(fees, charge_rate)
                ),
                "usd_rate": ser(item_rate),
                "usd_rate_source": item_rate_source,
                "charge_usd_rate": ser(charge_rate),
                "charge_usd_rate_source": charge_rate_source,
                "paid_amount": ser(item),
            }
        )
        enriched.append(payload)
    return enriched


def sum_field_usd(rows: list[dict[str, Any]], field: str) -> Decimal:
    return sum((dec(row.get(field)) for row in rows), Decimal("0"))


def marketplace_cost_rollups(rows: list[dict[str, Any]]) -> dict[str, object]:
    """USD totals for item / shipping parts / tax / fees on one marketplace."""

    return {
        "copies": len(rows),
        "item_usd": ser(sum_field_usd(rows, "item_amount_usd")),
        "shipping_usd": ser(sum_field_usd(rows, "shipping_amount_usd")),
        "shipping_domestic_usd": ser(
            sum_field_usd(rows, "shipping_domestic_usd")
        ),
        "shipping_international_usd": ser(
            sum_field_usd(rows, "shipping_international_usd")
        ),
        "tax_usd": ser(sum_field_usd(rows, "tax_amount_usd")),
        "tax_sales_usd": ser(sum_field_usd(rows, "tax_sales_usd")),
        "tax_customs_usd": ser(sum_field_usd(rows, "tax_customs_usd")),
        "fees_usd": ser(sum_field_usd(rows, "fee_amount_usd")),
        "fee_plan_usd": ser(sum_field_usd(rows, "fee_plan_usd")),
        "fee_service_usd": ser(sum_field_usd(rows, "fee_service_usd")),
        "fee_clearance_usd": ser(sum_field_usd(rows, "fee_clearance_usd")),
        "landed_usd": ser(sum_field_usd(rows, "purchase_total_usd")),
    }


def cost_breakdown_by_marketplace(
    enriched: list[dict[str, Any]],
) -> dict[str, dict[str, object]]:
    """Overall + per-marketplace rollups for charts and summary.json."""

    by: dict[str, list[dict[str, Any]]] = {}
    for row in enriched:
        by.setdefault(str(row.get("marketplace") or ""), []).append(row)
    ebay = by.get("ebay", [])
    buyee = by.get("buyee", [])
    recordcity = by.get("recordcity", [])
    return {
        "overall": marketplace_cost_rollups(ebay + buyee + recordcity),
        "ebay": marketplace_cost_rollups(ebay),
        "buyee": marketplace_cost_rollups(buyee),
        "recordcity": marketplace_cost_rollups(recordcity),
    }


def load_shelf_spend_rows(
    engine: Engine,
    account_id: str,
) -> list[dict[str, Any]]:
    """Owned copies ∪ purchased collector marks with bill package totals."""

    with engine.connect() as connection:
        rows = list(
            connection.execute(
                text(
                    """
                    with shelf as (
                      select
                        'owned_copy' as layer,
                        lower(o.source) as marketplace,
                        o.external_id::text as listing_id,
                        o.title,
                        o.seller,
                        o.paid_amount::numeric as paid_amount,
                        o.paid_currency,
                        o.paid_on,
                        o.delivered_on,
                        o.catalog_number,
                        o.pressing_id::text as pressing_id,
                        coalesce(o.billing_note, '') as billing_note,
                        coalesce(l.item_amount, o.paid_amount::numeric)
                          as item_amount,
                        l.shipping_amount,
                        l.tax_amount,
                        l.fee_amount,
                        h.currency as bill_currency,
                        h.external_order_id,
                        h.item_total as package_item,
                        h.shipping_total as package_shipping,
                        h.tax_total as package_tax,
                        h.grand_total as package_grand_total
                      from warehouse.owned_copy o
                      left join warehouse.collection_bill_line l
                        on l.account_id = o.account_id
                       and lower(l.marketplace) = lower(o.source)
                       and l.listing_id = o.external_id
                      left join warehouse.collection_bill h
                        on h.id = l.bill_id
                      where o.account_id = cast(:a as uuid)
                      union all
                      select
                        'auction_collector',
                        lower(col.marketplace::text),
                        col.listing_id::text,
                        coalesce(
                          nullif(btrim(a.title), ''),
                          col.manual_completeness_notes,
                          col.listing_id::text
                        ),
                        a.seller,
                        col.manual_purchase_price::numeric,
                        col.manual_purchase_currency,
                        col.manual_purchase_date,
                        col.manual_delivered_on,
                        coalesce(col.manual_catalog_number, a.catalog_number),
                        asg.pressing_id::text,
                        coalesce(col.manual_purchase_notes, ''),
                        coalesce(
                          l.item_amount,
                          col.manual_purchase_price::numeric
                        ),
                        l.shipping_amount,
                        l.tax_amount,
                        l.fee_amount,
                        h.currency,
                        h.external_order_id,
                        h.item_total,
                        h.shipping_total,
                        h.tax_total,
                        h.grand_total
                      from warehouse.auction_collector col
                      left join warehouse.auction a
                        on a.marketplace = col.marketplace
                       and a.listing_id = col.listing_id
                      left join warehouse.auction_pressing_assignment asg
                        on asg.marketplace = col.marketplace
                       and asg.listing_id = col.listing_id
                      left join warehouse.collection_bill_line l
                        on l.account_id = col.account_id
                       and lower(l.marketplace) =
                           lower(col.marketplace::text)
                       and l.listing_id = col.listing_id
                      left join warehouse.collection_bill h
                        on h.id = l.bill_id
                      where col.account_id = cast(:a as uuid)
                        and col.manual_purchased
                        and not exists (
                          select 1 from warehouse.owned_copy o
                          where o.account_id = col.account_id
                            and lower(o.source) =
                                lower(col.marketplace::text)
                            and o.external_id::text = col.listing_id::text
                        )
                    )
                    select * from shelf
                    order by marketplace, paid_on nulls last, listing_id
                    """
                ),
                {"a": account_id},
            ).mappings()
        )
    return [dict(row) for row in rows]
