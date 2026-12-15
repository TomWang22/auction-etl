"""Service modules reload only when files change."""

from __future__ import annotations

import importlib
import sys
from types import ModuleType

import auction_etl.browser.ebay_cdp as ebay_cdp
import auction_etl.browser.ebay_owner as ebay_owner
import auction_etl.streamlit_reload as reload_mod


def test_reload_modules_if_changed_skips_unchanged(monkeypatch) -> None:
    calls: list[ModuleType] = []

    def fake_reload(module: ModuleType) -> ModuleType:
        calls.append(module)
        return module

    monkeypatch.setattr(importlib, "reload", fake_reload)
    sample = reload_mod
    cache_key = "_auction_etl_test_reload_once"
    # Prime stamp.
    assert reload_mod.reload_modules_if_changed((sample,), cache_key=cache_key) is True
    calls.clear()
    assert reload_mod.reload_modules_if_changed((sample,), cache_key=cache_key) is False
    assert calls == []


def test_reload_ebay_owner_before_cdp_recovers_stale_owner() -> None:
    """Stale ebay_owner without cdp_endpoint_is_ready must reload cleanly."""

    assert hasattr(ebay_owner, "cdp_endpoint_is_ready")
    delattr(ebay_owner, "cdp_endpoint_is_ready")

    cache_key = "_auction_etl_test_ebay_reload_order"
    sys.modules[cache_key] = {"stamp": 0.0}

    assert reload_mod.reload_modules_if_changed(
        (ebay_owner, ebay_cdp),
        cache_key=cache_key,
    )
    assert hasattr(ebay_owner, "cdp_endpoint_is_ready")
    assert callable(ebay_cdp.ebay_cdp_url)
