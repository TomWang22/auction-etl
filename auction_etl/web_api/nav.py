"""Navigation metadata shared with the React shell (mirrors app/navigation.py)."""

from __future__ import annotations

from typing import Any

NAVIGATION_SECTIONS: tuple[dict[str, Any], ...] = (
    {
        "title": "Start here",
        "description": "Review a sale, bring in the latest ones, or match a new listing.",
        "default_open": True,
        "items": (
            {
                "label": "Home",
                "path": "/home",
                "help_text": "Start here and choose the job you want to do.",
            },
            {
                "label": "My collection",
                "path": "/collection",
                "help_text": (
                    "Shelf, Acquisition, and Spend — bring in eBay, Buyee, "
                    "and Record City copies, then see landed cost charts."
                ),
            },
            {
                "label": "Review marketplace sales",
                "path": "/",
                "help_text": (
                    "Search Yahoo Auctions, Yahoo フリマ, eBay, and Gripsweat "
                    "sales and inspect listing and pressing details."
                ),
            },
            {
                "label": "Refresh marketplace sales",
                "path": "/refresh",
                "help_text": (
                    "Check configured marketplaces for the latest available "
                    "sales and process the refreshed data."
                ),
            },
            {
                "label": "Artists to track",
                "path": "/artists",
                "help_text": (
                    "See which artists marketplace refreshes currently "
                    "search for and open those searches."
                ),
            },
            {
                "label": "Match new listings",
                "path": "/match",
                "help_text": (
                    "Review newly collected listings and connect each one "
                    "to the correct physical pressing."
                ),
            },
            {
                "label": "Check listing completeness",
                "path": "/completeness",
                "help_text": (
                    "Compare one auction copy with the expected contents "
                    "of its assigned pressing."
                ),
            },
        ),
    },
    {
        "title": "Analysis & reports",
        "description": "Sale history, pricing, data quality, and previous refresh results.",
        "default_open": True,
        "items": (
            {
                "label": "Sales by pressing",
                "path": "/sales-by-pressing",
                "help_text": (
                    "Analyze completed sales for exact catalog numbers "
                    "and physical pressings."
                ),
            },
            {
                "label": "Data quality & readiness",
                "path": "/data-quality",
                "help_text": (
                    "See which listings contain enough reviewed data "
                    "for reliable comparisons."
                ),
            },
            {
                "label": "Completeness history",
                "path": "/completeness-history",
                "help_text": (
                    "Review historical completeness snapshots and how "
                    "pressing assessments changed over time."
                ),
            },
            {
                "label": "Refresh history & exports",
                "path": "/refresh-history",
                "help_text": "Inspect previous refresh results and create reports or exports.",
            },
        ),
    },
    {
        "title": "Pressing library",
        "description": "Physical pressing identities, expected contents, and supporting evidence.",
        "default_open": False,
        "items": (
            {
                "label": "Manage pressings",
                "path": "/pressings",
                "help_text": (
                    "Create or update pressing identities, catalog numbers, "
                    "labels, matrices, countries, and years."
                ),
            },
            {
                "label": "Edit pressing contents",
                "path": "/pressing-contents",
                "help_text": (
                    "Define the components and quantities expected for "
                    "an exact physical pressing."
                ),
            },
            {
                "label": "Add pressing evidence",
                "path": "/evidence",
                "help_text": (
                    "Add reviewed evidence supporting pressing identity "
                    "or completeness claims."
                ),
            },
            {
                "label": "Review evidence in bulk",
                "path": "/evidence-bulk",
                "help_text": (
                    "Manage evidence sources and review multiple listing "
                    "observations together."
                ),
            },
        ),
    },
    {
        "title": "Advanced tools",
        "description": (
            "Less frequently used configuration, cleanup, and audited "
            "reference-maintenance tools."
        ),
        "default_open": False,
        "items": (
            {
                "label": "Guided pressing workflow",
                "path": "/guided-workflow",
                "help_text": (
                    "Work through pressing identity, evidence, completeness, "
                    "condition, comparables, and readiness."
                ),
            },
            {
                "label": "Normalize & clean data",
                "path": "/normalize",
                "help_text": (
                    "Resolve structured cleanup, normalization, and "
                    "comparable-data decisions."
                ),
            },
            {
                "label": "Scoring rules",
                "path": "/scoring-rules",
                "help_text": (
                    "Review the explicit rules used to calculate listing "
                    "and market verdicts."
                ),
            },
            {
                "label": "Media rules & defaults",
                "path": "/media-rules",
                "help_text": (
                    "Configure expected component behavior for LPs, CDs, "
                    "cassettes, DVDs, and other media."
                ),
            },
            {
                "label": "Advanced record maintenance",
                "path": "/record-maintenance",
                "help_text": (
                    "Maintain low-level reference records, revision history, "
                    "restores, and audited bulk imports."
                ),
            },
        ),
    },
)
