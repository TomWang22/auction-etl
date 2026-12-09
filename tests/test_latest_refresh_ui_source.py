"""Static contract tests for the latest-auction Streamlit page."""

from __future__ import annotations

from pathlib import Path


PAGE_PATH = Path(
    "app/pages/3_Latest_Auction_Refresh.py"
)


def test_latest_refresh_page_contains_required_controls() -> None:
    """The page should expose the complete reporting workflow."""
    source = PAGE_PATH.read_text(
        encoding="utf-8"
    )

    required_labels = (
        "Latest Auction Refresh",
        "Inspect recent ingestion",
        "Recent additions only",
        "First-seen range",
        "Auction-ended range",
        "Media-type breakdown",
        "Report fields",
        "Download formatted CSV",
        "Allowed media classifications",
        "Manual and effective classification fields",
    )

    for label in required_labels:
        assert label in source

    assert 'value=False' in source
    assert '"yahoo_auction"' in source
    assert '"yahoo_fleamarket"' in source
    assert "collector_review.py" in source
    assert "app/collector_review.py" not in source
    assert "value=100_000" in source or "value=100000" in source


def test_refresh_requires_explicit_run_confirmation() -> None:
    """The complete refresh must retain an explicit confirmation."""
    source = PAGE_PATH.read_text(
        encoding="utf-8"
    )

    assert 'confirmation.strip().upper() == "RUN"' in source
    assert "disabled=not refresh_enabled" in source
