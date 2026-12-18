"""Contracts for Sales by pressing completed-auction analytics."""

from __future__ import annotations

from pathlib import Path


PAGE = (
    Path(__file__).resolve().parents[1]
    / "app"
    / "pages"
    / "2_Pressing_Analytics.py"
)


def page_source() -> str:
    return PAGE.read_text(encoding="utf-8")


def function_block(name: str) -> str:
    source = page_source()
    start = source.index(f"def {name}(")
    nxt = source.find("\ndef ", start + 1)
    return source[start:nxt]


def test_completed_sales_include_every_scraped_platform() -> None:
    """BIN, Best Offer, and auctions with a missing bid stay in the chart."""
    source = page_source()

    assert "COALESCE(sale.bid_count, -1) = 0" in source
    assert "FIXED_PRICE_OBO" in source
    assert "Buy It Now" in source
    assert "Best Offer" in source
    assert "display_title" in source
    assert "cover_url" in source
    assert "gross_price_usd" in source
    assert "english_album_title" in source
    assert "ImageColumn" in source
    assert "Original price" in source
    assert "original_release_year" in source
    assert "ANALYTICS_MEDIA_SQL" in function_block("load_catalog_options")
    assert "artist_name" in function_block("_pressing_choice_label")
    assert "pressings_for_tracked_artist" in source
    assert "manual_purchase_price" in source
    assert "ascending=[True, True, True]" in source
    assert "release_year DESC" not in source
    assert "sale.currency = :currency" not in source
    assert "at least one bid" not in source.casefold()
    for name in (
        "load_catalog_options",
        "load_filter_values",
        "load_date_bounds",
        "load_sales",
    ):
        block = function_block(name)
        assert "COMPLETED_SALE_PREDICATE" in block


def test_analytics_media_sql_does_not_force_bare_vinyl_to_lp() -> None:
    """Discogs Vinyl without size must not become LP in Sales by pressing."""
    from auction_etl.services import pressing_analytics

    sql = pressing_analytics.ANALYTICS_MEDIA_SQL
    page_sql = page_source()
    assert "THEN 'LP'" not in sql
    assert "THEN 'EP_7_INCH'" in sql
    assert "'VINYL'" in sql
    assert "THEN 'LP'" not in page_sql.split("ANALYTICS_MEDIA_SQL")[1].split('"""')[1]
    assert "opening_at" in Path(
        __file__
    ).resolve().parents[1].joinpath(
        "auction_etl/services/pressing_analytics.py"
    ).read_text(encoding="utf-8")
    assert "fx_rate_to_usd" in Path(
        __file__
    ).resolve().parents[1].joinpath(
        "auction_etl/services/pressing_analytics.py"
    ).read_text(encoding="utf-8")


def test_catalog_options_group_by_matrix_not_media_split() -> None:
    """One catalog/matrix must not fan out into LP + 7\" duplicate rows."""
    from auction_etl.services import pressing_analytics

    source = Path(
        __file__
    ).resolve().parents[1].joinpath(
        "auction_etl/services/pressing_analytics.py"
    ).read_text(encoding="utf-8")
    block_start = source.index("def load_catalog_options(")
    block_end = source.index("\ndef load_sales_for_catalog(", block_start)
    block = source[block_start:block_end]
    assert "WITH tagged AS" in block
    assert "canonical AS" in block
    assert "DISTINCT ON (catalog_fold)" in block
    assert "_CATALOG_FOLD_EXPR" in block
    assert "GROUP BY\n            sale.effective_catalog_number,\n            {ANALYTICS_MEDIA_SQL}" not in block
    assert "del media_type" in source[source.index("def load_sales_for_catalog(") :]
    assert "DISTINCT ON (catalog_fold)" in function_block("load_catalog_options")
    assert pressing_analytics._MEDIA_RANK_SQL
    assert pressing_analytics._CATALOG_FOLD_EXPR


def test_catalog_release_year_prefers_pressing_not_original_for_upjy() -> None:
    """UPJY / MHCL represses must not sort under the 1970s family year."""
    from auction_etl.services import pressing_analytics

    sql = pressing_analytics._RELEASE_YEAR_SQL
    assert "MODE() WITHIN GROUP" in sql
    assert "UPJY" in sql
    assert "original_release_year" in sql
    assert "catalog_fold !~*" in sql
    page = page_source()
    assert "UPJY|UPCY|UPBH|UICY|UICZ|MHCL|PROT" in page
    assert "LEAST(" not in function_block("load_catalog_options")


def test_catalog_fold_equates_space_and_hyphen() -> None:
    """MRM 1002 and MRM-1002 must share one Sales-by-pressing row."""
    from auction_etl.services import pressing_analytics
    from auction_etl.services.discogs_identity import fold_catalog

    assert fold_catalog("MRM 1002") == fold_catalog("MRM-1002") == "MRM1002"
    assert "regexp_replace" in pressing_analytics._CATALOG_FOLD_EXPR
    assert "_CATALOG_FOLD_EXPR" in Path(
        __file__
    ).resolve().parents[1].joinpath(
        "auction_etl/services/pressing_analytics.py"
    ).read_text(encoding="utf-8")
    assert "_CATALOG_FOLD_EXPR" in page_source()


def test_sales_for_catalog_overlays_owned_purchase() -> None:
    """Purchased marks join onto comparable sales as Bought + purchase_price."""
    from auction_etl.services import pressing_analytics

    source = Path(
        __file__
    ).resolve().parents[1].joinpath(
        "auction_etl/services/pressing_analytics.py"
    ).read_text(encoding="utf-8")
    block = source[source.index("def load_sales_for_catalog(") :]
    assert "account_id" in block
    assert "auction_collector owned" in block
    assert "manual_purchase_price" in block
    assert "Bought" in block
    assert "ownership" in block
    # Owned copies without gross_price still appear as Bought history points.
    assert "manual_purchase_date::timestamptz" in block
    assert "account_id" in pressing_analytics.load_sales_for_catalog.__code__.co_varnames


def test_streamlit_tables_use_printf_money_not_altair_format() -> None:
    """NumberColumn must use $%.2f, not Altair's , .2f which renders literally."""
    source = page_source()
    summary = function_block("render_marketplace_summary")
    sales = function_block("render_comparable_sales")

    assert "def streamlit_money_format(" in source
    assert "format=streamlit_money_format(" in summary
    assert "format=streamlit_money_format(" in sales
    assert "format=currency_format(" not in summary
    assert "format=currency_format(" not in sales
    assert '",.2f"' not in summary
    assert '",.2f"' not in sales


def test_price_history_hover_includes_discogs_condition() -> None:
    """Dot hover must report media/sleeve condition like a Discogs sale."""
    history = function_block("render_price_history")

    assert 'title="Media condition"' in history
    assert 'title="Sleeve condition"' in history
    assert 'title="Bids"' in history
    assert 'title="Listing"' in history
    assert "mark_line" not in history
    assert "mark_circle" in history


def test_sales_history_with_condition_renders_under_the_chart() -> None:
    """The comparable-sale table belongs under the diagram, not only in a tab."""
    history_tab = function_block("main")
    history_start = history_tab.index("with history_tab:")
    next_tab = history_tab.index("with distribution_tab:")
    block = history_tab[history_start:next_tab]

    assert "render_price_history(" in block
    assert "Sales history" in block
    assert "render_comparable_sales(" in block
    assert '"media_condition"' in page_source()
    assert '"cover_condition"' in page_source()
