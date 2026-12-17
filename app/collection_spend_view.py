"""My collection → Spend view: line charts + platform filter + expense table."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any, Literal

import altair as alt
import pandas as pd
import streamlit as st

from auction_etl.database.session import engine
from auction_etl.services.collection_spend import (
    cost_breakdown_by_marketplace,
    dec,
    enrich_spend_rows,
    load_shelf_spend_rows,
)

MARKET_LABELS = {
    "ebay": "eBay",
    "buyee": "Buyee",
    "recordcity": "Record City",
    "discogs": "Discogs",
    "facebook": "Facebook",
}
MARKET_KEYS = ("ebay", "buyee", "recordcity", "discogs", "facebook")
PLATFORM_ALL = "All platforms"
BUCKET_ORDER = ("Item", "Shipping", "Tax", "Fees")
BUCKET_COLORS = ["#1F4B5A", "#3D7C8C", "#A33B3B", "#2F7A6D"]
Period = Literal["Week", "Month", "Year"]

_SPEND_CSS = """
<style>
@import url("https://fonts.googleapis.com/css2?family=Fraunces:opsz,wght@9..144,600;9..144,700&family=Sora:wght@400;600;700&display=swap");
.spend-shell {
  --spend-ink: #10262f;
  --spend-muted: #4d646e;
  --spend-line: #cdd9de;
  --spend-paper: #edf3f5;
  --spend-accent: #1f6f78;
  font-family: "Sora", "Avenir Next", "Segoe UI", sans-serif;
}
.spend-kicker {
  color: var(--spend-accent);
  font-family: "Sora", sans-serif;
  font-size: 0.72rem;
  font-weight: 700;
  letter-spacing: 0.14em;
  text-transform: uppercase;
  margin: 0 0 0.4rem;
}
.spend-lead {
  color: var(--spend-muted);
  font-size: 1.02rem;
  line-height: 1.45;
  margin: 0 0 1.15rem;
  max-width: 38rem;
}
.spend-metrics {
  display: grid;
  grid-template-columns: repeat(5, minmax(0, 1fr));
  gap: 0.7rem;
  margin: 0.35rem 0 1.2rem;
}
.spend-metric {
  background:
    radial-gradient(120% 80% at 100% 0%, rgba(31, 111, 120, 0.08), transparent 55%),
    linear-gradient(180deg, #ffffff 0%, var(--spend-paper) 100%);
  border: 1px solid var(--spend-line);
  border-radius: 0.65rem;
  padding: 0.9rem 1rem 1rem;
}
.spend-metric .label {
  color: var(--spend-muted);
  font-size: 0.72rem;
  letter-spacing: 0.08em;
  text-transform: uppercase;
}
.spend-metric .value {
  color: var(--spend-ink);
  font-family: "Fraunces", Georgia, serif;
  font-size: 1.55rem;
  font-variant-numeric: tabular-nums;
  font-weight: 700;
  line-height: 1.15;
  margin-top: 0.3rem;
}
.spend-metric.landed {
  border-color: #9fc0c4;
  box-shadow: inset 0 -3px 0 var(--spend-accent);
}
.spend-section {
  margin: 0.55rem 0 0.4rem;
  color: var(--spend-ink);
  font-family: "Fraunces", Georgia, serif;
  font-size: 1.2rem;
  font-weight: 700;
}
@media (max-width: 900px) {
  .spend-metrics { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
</style>
"""


def _money_usd(value: object) -> str:
    amount = dec(value)
    return f"${amount:,.2f}"


def _paid_on_date(value: object) -> date | None:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    if not text or text.casefold() in {"nan", "nat", "none"}:
        return None
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


@st.cache_data(ttl=300, show_spinner="Loading spend…")
def cached_spend_rows(account_id: str) -> list[dict[str, Any]]:
    """Shelf purchase rows with USD cost buckets (cached)."""

    raw = load_shelf_spend_rows(engine, account_id)
    enriched = enrich_spend_rows(raw)
    return [
        row
        for row in enriched
        if str(row.get("marketplace") or "").casefold() in set(MARKET_KEYS)
    ]


def _filter_rows(
    rows: list[dict[str, Any]],
    *,
    platform: str,
) -> list[dict[str, Any]]:
    if platform == PLATFORM_ALL:
        return rows
    wanted = {
        label: key for key, label in MARKET_LABELS.items()
    }.get(platform)
    if wanted is None:
        return rows
    return [
        row
        for row in rows
        if str(row.get("marketplace") or "").casefold() == wanted
    ]


def _rollup_frame(rollups: dict[str, dict[str, object]]) -> pd.DataFrame:
    rows: list[dict[str, object]] = []
    for market in MARKET_KEYS:
        block = rollups.get(market) or {}
        label = MARKET_LABELS[market]
        for bucket, field in (
            ("Item", "item_usd"),
            ("Shipping", "shipping_usd"),
            ("Tax", "tax_usd"),
            ("Fees", "fees_usd"),
        ):
            rows.append(
                {
                    "marketplace": label,
                    "bucket": bucket,
                    "usd": float(dec(block.get(field))),
                }
            )
    frame = pd.DataFrame(rows)
    if not frame.empty:
        frame["bucket"] = pd.Categorical(
            frame["bucket"],
            categories=list(BUCKET_ORDER),
            ordered=True,
        )
    return frame


def _buyee_detail_frame(rollups: dict[str, dict[str, object]]) -> pd.DataFrame:
    block = rollups.get("buyee") or {}
    rows = [
        ("Domestic shipping", block.get("shipping_domestic_usd")),
        ("International shipping", block.get("shipping_international_usd")),
        ("Customs", block.get("tax_customs_usd")),
        ("Plan fee", block.get("fee_plan_usd")),
        ("Service fee", block.get("fee_service_usd")),
        ("Clearance", block.get("fee_clearance_usd")),
    ]
    return pd.DataFrame(
        [
            {"part": label, "usd": float(dec(value))}
            for label, value in rows
            if dec(value) > 0
        ]
    )


def _period_key(day: date, period: Period) -> str:
    if period == "Year":
        return f"{day.year}"
    if period == "Month":
        return f"{day.year:04d}-{day.month:02d}"
    monday = day - timedelta(days=day.weekday())
    return monday.isoformat()


def _period_label(key: str, period: Period) -> str:
    if period == "Year":
        return key
    if period == "Month":
        year, month = key.split("-")
        return date(int(year), int(month), 1).strftime("%b %Y")
    day = date.fromisoformat(key)
    return f"Week of {day.strftime('%b %-d, %Y')}"


def spending_over_time(
    rows: list[dict[str, Any]],
    *,
    period: Period,
) -> pd.DataFrame:
    """Period × cost-bucket totals for line charts (not a scatter of copies)."""

    points: list[dict[str, object]] = []
    for row in rows:
        day = _paid_on_date(row.get("paid_on"))
        if day is None:
            continue
        key = _period_key(day, period)
        for bucket, field in (
            ("Item", "item_amount_usd"),
            ("Shipping", "shipping_amount_usd"),
            ("Tax", "tax_amount_usd"),
            ("Fees", "fee_amount_usd"),
        ):
            amount = float(dec(row.get(field)))
            if amount == 0:
                continue
            points.append(
                {
                    "period_key": key,
                    "period": _period_label(key, period),
                    "bucket": bucket,
                    "usd": amount,
                }
            )
    if not points:
        return pd.DataFrame(columns=["period_key", "period", "bucket", "usd"])
    frame = (
        pd.DataFrame(points)
        .groupby(["period_key", "period", "bucket"], as_index=False)["usd"]
        .sum()
        .sort_values("period_key")
    )
    frame["bucket"] = pd.Categorical(
        frame["bucket"],
        categories=list(BUCKET_ORDER),
        ordered=True,
    )
    return frame


def _expense_table(rows: list[dict[str, Any]]) -> pd.DataFrame:
    table_rows: list[dict[str, object]] = []
    for row in sorted(
        rows,
        key=lambda item: (
            str(item.get("paid_on") or ""),
            str(item.get("marketplace") or ""),
            str(item.get("listing_id") or ""),
        ),
    ):
        market = str(row.get("marketplace") or "").casefold()
        title = str(row.get("title") or "").strip()
        table_rows.append(
            {
                "Paid on": str(row.get("paid_on") or "")[:10],
                "Marketplace": MARKET_LABELS.get(market, market.title()),
                "Listing": str(row.get("listing_id") or ""),
                "Title": title[:72],
                "Item": _money_usd(row.get("item_amount_usd")),
                "Shipping": _money_usd(row.get("shipping_amount_usd")),
                "Tax": _money_usd(row.get("tax_amount_usd")),
                "Fees": _money_usd(row.get("fee_amount_usd")),
                "Landed": _money_usd(row.get("purchase_total_usd")),
                "Ship domestic": _money_usd(row.get("shipping_domestic_usd")),
                "Ship intl": _money_usd(row.get("shipping_international_usd")),
            }
        )
    return pd.DataFrame(table_rows)


def _metric_strip(overall: dict[str, object]) -> None:
    cards = (
        ("Item", overall.get("item_usd"), False),
        ("Shipping", overall.get("shipping_usd"), False),
        ("Tax", overall.get("tax_usd"), False),
        ("Fees", overall.get("fees_usd"), False),
        ("Landed", overall.get("landed_usd"), True),
    )
    cells = []
    for label, value, landed in cards:
        klass = "spend-metric landed" if landed else "spend-metric"
        cells.append(
            f'<div class="{klass}"><div class="label">{label}</div>'
            f'<div class="value">{_money_usd(value)}</div></div>'
        )
    st.markdown(
        '<div class="spend-shell"><div class="spend-metrics">'
        + "".join(cells)
        + "</div></div>",
        unsafe_allow_html=True,
    )


def render_collection_spend(*, account_id: str) -> None:
    """Spend view inside My collection: filterable line charts + expense table."""

    st.markdown(_SPEND_CSS, unsafe_allow_html=True)
    st.markdown(
        '<div class="spend-shell">'
        '<div class="spend-kicker">Spend</div>'
        '<p class="spend-lead">Item, shipping, tax, and fees over time. '
        "Filter one marketplace or keep all platforms together.</p>"
        "</div>",
        unsafe_allow_html=True,
    )

    rows = cached_spend_rows(account_id)
    if not rows:
        st.info("No purchases on the shelf yet. Bring them in on Acquisition.")
        return

    platform = st.radio(
        "Platform",
        (PLATFORM_ALL, "eBay", "Buyee", "Record City"),
        horizontal=True,
        key="collection-spend-platform",
        help="All platforms together, or one marketplace at a time.",
    )
    filtered = _filter_rows(rows, platform=platform)
    rollups = cost_breakdown_by_marketplace(filtered)
    overall = rollups.get("overall") or {}
    if not filtered:
        st.info(f"No {platform} purchases on the shelf yet.")
        return

    _metric_strip(overall)

    period = st.radio(
        "Spending over time",
        ("Week", "Month", "Year"),
        index=1,
        horizontal=True,
        key="collection-spend-period",
        help="Totals for each week, month, or year — one line per cost bucket.",
    )
    timeline = spending_over_time(filtered, period=period)  # type: ignore[arg-type]
    if not timeline.empty:
        order = (
            timeline[["period_key", "period"]]
            .drop_duplicates()
            .sort_values("period_key")["period"]
            .tolist()
        )
        chart = (
            alt.Chart(timeline)
            .mark_line(point=True, strokeWidth=2.4)
            .encode(
                x=alt.X(
                    "period:N",
                    title=None,
                    sort=order,
                    axis=alt.Axis(labelAngle=-30, labelColor="#5c6b73"),
                ),
                y=alt.Y(
                    "usd:Q",
                    title="USD",
                    axis=alt.Axis(format="$,.0f", labelColor="#5c6b73"),
                ),
                color=alt.Color(
                    "bucket:N",
                    title=None,
                    sort=list(BUCKET_ORDER),
                    scale=alt.Scale(
                        domain=list(BUCKET_ORDER),
                        range=BUCKET_COLORS,
                    ),
                    legend=alt.Legend(orient="bottom", title=None),
                ),
                tooltip=[
                    alt.Tooltip("period:N", title=period),
                    alt.Tooltip("bucket:N", title="Bucket"),
                    alt.Tooltip("usd:Q", title="USD", format="$,.2f"),
                ],
            )
            .properties(height=340)
            .configure_view(strokeWidth=0)
            .configure_axis(gridColor="#e6eef1", domainColor="#d7e0e4")
        )
        st.altair_chart(chart, width="stretch")
    else:
        st.info("No paid-on dates yet, so a time chart cannot be drawn.")

    stack = _rollup_frame(rollups)
    if platform == PLATFORM_ALL:
        left, right = st.columns(2)
        with left:
            st.markdown(
                '<div class="spend-shell"><div class="spend-section">'
                "By marketplace</div></div>",
                unsafe_allow_html=True,
            )
            if not stack.empty and stack["usd"].sum() > 0:
                market_chart = (
                    alt.Chart(stack)
                    .mark_bar(cornerRadiusTopLeft=3, cornerRadiusTopRight=3)
                    .encode(
                        x=alt.X(
                            "marketplace:N",
                            title=None,
                            sort=["eBay", "Buyee", "Record City"],
                        ),
                        y=alt.Y("usd:Q", title="USD", stack="zero"),
                        color=alt.Color(
                            "bucket:N",
                            title=None,
                            sort=list(BUCKET_ORDER),
                            scale=alt.Scale(
                                domain=list(BUCKET_ORDER),
                                range=BUCKET_COLORS,
                            ),
                            legend=alt.Legend(orient="bottom", title=None),
                        ),
                        tooltip=[
                            alt.Tooltip("marketplace:N", title="Marketplace"),
                            alt.Tooltip("bucket:N", title="Bucket"),
                            alt.Tooltip("usd:Q", title="USD", format="$,.2f"),
                        ],
                    )
                    .properties(height=280)
                    .configure_view(strokeWidth=0)
                )
                st.altair_chart(market_chart, width="stretch")
        with right:
            st.markdown(
                '<div class="spend-shell"><div class="spend-section">'
                "Buyee fees & postage</div></div>",
                unsafe_allow_html=True,
            )
            buyee = _buyee_detail_frame(rollups)
            if buyee.empty:
                st.caption("No Buyee domestic/intl/proxy lines on the shelf yet.")
            else:
                detail = (
                    alt.Chart(buyee)
                    .mark_bar(cornerRadiusTopRight=3, cornerRadiusBottomRight=3)
                    .encode(
                        x=alt.X("usd:Q", title="USD"),
                        y=alt.Y(
                            "part:N",
                            title=None,
                            sort=[
                                "Domestic shipping",
                                "International shipping",
                                "Customs",
                                "Plan fee",
                                "Service fee",
                                "Clearance",
                            ],
                        ),
                        color=alt.value("#1F4B5A"),
                        tooltip=[
                            alt.Tooltip("part:N", title="Part"),
                            alt.Tooltip("usd:Q", title="USD", format="$,.2f"),
                        ],
                    )
                    .properties(height=280)
                    .configure_view(strokeWidth=0)
                )
                st.altair_chart(detail, width="stretch")
    elif platform == "Buyee":
        left, right = st.columns(2)
        with left:
            st.markdown(
                '<div class="spend-shell"><div class="spend-section">'
                "Cost mix</div></div>",
                unsafe_allow_html=True,
            )
            mix = stack.loc[stack["marketplace"].eq("Buyee")] if not stack.empty else stack
            if not mix.empty and mix["usd"].sum() > 0:
                mix_chart = (
                    alt.Chart(mix)
                    .mark_bar()
                    .encode(
                        x=alt.X("usd:Q", title="USD"),
                        y=alt.Y(
                            "bucket:N",
                            title=None,
                            sort=list(BUCKET_ORDER),
                        ),
                        color=alt.Color(
                            "bucket:N",
                            title=None,
                            sort=list(BUCKET_ORDER),
                            scale=alt.Scale(
                                domain=list(BUCKET_ORDER),
                                range=BUCKET_COLORS,
                            ),
                            legend=None,
                        ),
                        tooltip=[
                            alt.Tooltip("bucket:N", title="Bucket"),
                            alt.Tooltip("usd:Q", title="USD", format="$,.2f"),
                        ],
                    )
                    .properties(height=280)
                    .configure_view(strokeWidth=0)
                )
                st.altair_chart(mix_chart, width="stretch")
        with right:
            st.markdown(
                '<div class="spend-shell"><div class="spend-section">'
                "Buyee fees & postage</div></div>",
                unsafe_allow_html=True,
            )
            buyee = _buyee_detail_frame(rollups)
            if buyee.empty:
                st.caption("No Buyee domestic/intl/proxy lines on the shelf yet.")
            else:
                detail = (
                    alt.Chart(buyee)
                    .mark_bar()
                    .encode(
                        x=alt.X("usd:Q", title="USD"),
                        y=alt.Y(
                            "part:N",
                            title=None,
                            sort=[
                                "Domestic shipping",
                                "International shipping",
                                "Customs",
                                "Plan fee",
                                "Service fee",
                                "Clearance",
                            ],
                        ),
                        color=alt.value("#1F4B5A"),
                        tooltip=[
                            alt.Tooltip("part:N", title="Part"),
                            alt.Tooltip("usd:Q", title="USD", format="$,.2f"),
                        ],
                    )
                    .properties(height=280)
                    .configure_view(strokeWidth=0)
                )
                st.altair_chart(detail, width="stretch")
    else:
        st.markdown(
            '<div class="spend-shell"><div class="spend-section">'
            "Cost mix</div></div>",
            unsafe_allow_html=True,
        )
        mix = stack.loc[stack["marketplace"].eq(platform)] if not stack.empty else stack
        if not mix.empty and mix["usd"].sum() > 0:
            mix_chart = (
                alt.Chart(mix)
                .mark_bar()
                .encode(
                    x=alt.X("usd:Q", title="USD"),
                    y=alt.Y(
                        "bucket:N",
                        title=None,
                        sort=list(BUCKET_ORDER),
                    ),
                    color=alt.Color(
                        "bucket:N",
                        title=None,
                        sort=list(BUCKET_ORDER),
                        scale=alt.Scale(
                            domain=list(BUCKET_ORDER),
                            range=BUCKET_COLORS,
                        ),
                        legend=None,
                    ),
                    tooltip=[
                        alt.Tooltip("bucket:N", title="Bucket"),
                        alt.Tooltip("usd:Q", title="USD", format="$,.2f"),
                    ],
                )
                .properties(height=220)
                .configure_view(strokeWidth=0)
            )
            st.altair_chart(mix_chart, width="stretch")

    st.markdown(
        '<div class="spend-shell"><div class="spend-section">'
        "Expense table</div></div>",
        unsafe_allow_html=True,
    )
    st.caption("One row per copy — shipping, tax, and fees live here.")
    expenses = _expense_table(filtered)
    st.dataframe(
        expenses,
        hide_index=True,
        width="stretch",
        height=min(520, 48 + 28 * max(len(expenses), 1)),
    )

    with st.expander("Marketplace totals"):
        summary_rows = []
        if platform == PLATFORM_ALL:
            keys: tuple[str, ...] = (*MARKET_KEYS, "overall")
        else:
            key = next(
                (k for k, label in MARKET_LABELS.items() if label == platform),
                "overall",
            )
            keys = (key,)
        for key in keys:
            block = rollups.get(key) or {}
            summary_rows.append(
                {
                    "Marketplace": MARKET_LABELS.get(key, "Overall"),
                    "Copies": block.get("copies") or 0,
                    "Item": _money_usd(block.get("item_usd")),
                    "Shipping": _money_usd(block.get("shipping_usd")),
                    "Tax": _money_usd(block.get("tax_usd")),
                    "Fees": _money_usd(block.get("fees_usd")),
                    "Landed": _money_usd(block.get("landed_usd")),
                }
            )
        st.dataframe(pd.DataFrame(summary_rows), hide_index=True, width="stretch")
