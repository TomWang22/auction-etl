import json
from pathlib import Path

import pytest

from auction_etl.browser.ebay_cdp import (
    DEFAULT_EBAY_PROFILE,
    connect_ebay_cdp_context,
    ebay_cdp_url,
    ebay_profile_name,
    open_ebay_context,
)
from auction_etl.browser.manager import (
    BrowserManager,
    ebay_context_storage_state,
    ebay_storage_state_health,
    is_ebay_first_party_cookie_domain,
    is_ebay_storage_profile,
    is_ebay_waf_cookie,
)


def test_manager_starts_empty():
    manager = BrowserManager()

    assert manager._contexts == {}


def test_manager_prefers_live_ebay_cdp(monkeypatch, tmp_path):
    monkeypatch.setenv("AUCTION_EBAY_CDP_URL", "http://127.0.0.1:9223")
    source = Path("auction_etl/browser/manager.py").read_text(encoding="utf-8")
    assert "connect_ebay_cdp_context" in source
    assert "AUCTION_BROWSER_EBAY cdp=true" in source


def test_manager_rejects_stale_jar_without_cdp(tmp_path):
    source = Path("auction_etl/browser/manager.py").read_text(encoding="utf-8")
    assert "AUCTION_BROWSER_EBAY_STATE_STALE" in source
    assert "raise RuntimeError" in source


def test_ebay_cdp_url_reads_environment(monkeypatch):
    monkeypatch.setenv("AUCTION_EBAY_CDP_URL", "http://127.0.0.1:9223")
    assert ebay_cdp_url() == "http://127.0.0.1:9223"


def test_ebay_profile_name_defaults_to_cdp_facerecords(monkeypatch):
    monkeypatch.delenv("AUCTION_EBAY_PROFILE", raising=False)
    assert ebay_profile_name() == DEFAULT_EBAY_PROFILE


def test_connect_ebay_cdp_context_requires_exactly_one_context() -> None:
    class Browser:
        contexts: list[object] = []

    class Chromium:
        def connect_over_cdp(self, endpoint_url: str) -> Browser:
            assert endpoint_url == "http://127.0.0.1:9223"
            return Browser()

    class Playwright:
        chromium = Chromium()

    with pytest.raises(
        RuntimeError,
        match="Expected exactly one browser context from eBay CDP; found 0.",
    ):
        connect_ebay_cdp_context(
            Playwright(),
            "http://127.0.0.1:9223",
        )


def test_open_ebay_context_prefers_cdp(monkeypatch, tmp_path: Path) -> None:
    context = object()

    class Browser:
        contexts = [context]

    browser = Browser()

    class Chromium:
        def connect_over_cdp(self, endpoint_url: str) -> Browser:
            assert endpoint_url == "http://127.0.0.1:9223"
            return browser

        def launch_persistent_context(self, **options):
            raise AssertionError(f"unexpected fallback launch: {options}")

    class Playwright:
        chromium = Chromium()

    monkeypatch.setenv("AUCTION_EBAY_CDP_URL", "http://127.0.0.1:9223")

    result = open_ebay_context(
        Playwright(),
        profile_dir=tmp_path,
        headless=True,
        launch_options={},
        storage_state=None,
    )

    assert result == (context, False, browser)


def test_open_ebay_context_launches_headed_persistent_fallback(
    monkeypatch,
    tmp_path: Path,
) -> None:
    launched: list[dict[str, object]] = []
    added_cookies: list[list[dict[str, object]]] = []

    class Context:
        def add_cookies(self, cookies):
            added_cookies.append(cookies)

    context = Context()

    class Chromium:
        def launch_persistent_context(self, **options):
            launched.append(options)
            return context

    class Playwright:
        chromium = Chromium()

    storage_state = {
        "cookies": [{"name": "ebay", "value": "session"}],
        "origins": [],
    }
    monkeypatch.delenv("AUCTION_EBAY_CDP_URL", raising=False)

    result = open_ebay_context(
        Playwright(),
        profile_dir=tmp_path,
        headless=False,
        launch_options={"channel": "chrome"},
        storage_state=storage_state,
    )

    assert launched == [
        {
            "channel": "chrome",
            "user_data_dir": str(tmp_path),
            "headless": False,
        }
    ]
    assert added_cookies == [storage_state["cookies"]]
    assert result == (context, True, None)


def test_open_ebay_context_rejects_headless_fallback(
    monkeypatch,
    tmp_path: Path,
) -> None:
    class Chromium:
        def launch_persistent_context(self, **options):
            raise AssertionError(f"unexpected fallback launch: {options}")

    class Playwright:
        chromium = Chromium()

    monkeypatch.delenv("AUCTION_EBAY_CDP_URL", raising=False)

    with pytest.raises(
        ValueError,
        match="eBay persistent browser fallback must be headed",
    ):
        open_ebay_context(
            Playwright(),
            profile_dir=tmp_path,
            headless=True,
            launch_options={},
            storage_state=None,
        )


def test_is_ebay_storage_profile() -> None:
    assert is_ebay_storage_profile("ebay-public") is True
    assert is_ebay_storage_profile("ebay-owner") is True
    assert is_ebay_storage_profile("buyee") is False


def test_is_ebay_waf_cookie_covers_incapsula_stamps() -> None:
    assert is_ebay_waf_cookie("ak_bmsc") is True
    assert is_ebay_waf_cookie("__uzmc") is True
    assert is_ebay_waf_cookie("__ssuzjsr2") is True
    assert is_ebay_waf_cookie("tmx_guid") is True
    assert is_ebay_waf_cookie("nonsession") is False


def test_is_ebay_first_party_cookie_domain() -> None:
    assert is_ebay_first_party_cookie_domain(".ebay.com") is True
    assert is_ebay_first_party_cookie_domain("www.ebay.com") is True
    assert is_ebay_first_party_cookie_domain(".pubmatic.com") is False
    assert is_ebay_first_party_cookie_domain("src.ebay-us.com") is False


def test_ebay_storage_state_health_flags_missing_abck(
    tmp_path: Path,
) -> None:
    path = tmp_path / "ebay-storage-state.json"
    path.write_text(
        json.dumps(
            {
                "cookies": [
                    {
                        "name": "nonsession",
                        "value": "keep",
                        "domain": ".ebay.com",
                        "path": "/",
                        "expires": -1,
                    },
                    {
                        "name": "ak_bmsc",
                        "value": "expired",
                        "domain": ".ebay.com",
                        "path": "/",
                        "expires": 1,
                    },
                ],
                "origins": [],
            }
        ),
        encoding="utf-8",
    )

    health = ebay_storage_state_health(path, now=1_000.0)
    assert health["healthy"] is False
    assert "_abck" in health["missing_critical"]
    assert "ak_bmsc" in health["expired_sensors"]


def test_ebay_context_storage_state_keeps_sensor_drops_expired(
    tmp_path: Path,
) -> None:
    path = tmp_path / "ebay-storage-state.json"
    path.write_text(
        json.dumps(
            {
                "cookies": [
                    {
                        "name": "nonsession",
                        "value": "keep",
                        "domain": ".ebay.com",
                        "path": "/",
                        "expires": -1,
                    },
                    {
                        "name": "ak_bmsc",
                        "value": "sensor",
                        "domain": ".ebay.com",
                        "path": "/",
                        "expires": 9_999_999_999,
                    },
                    {
                        "name": "oldsid",
                        "value": "expired",
                        "domain": ".ebay.com",
                        "path": "/",
                        "expires": 1,
                    },
                ],
                "origins": [],
            }
        ),
        encoding="utf-8",
    )

    state = ebay_context_storage_state(path)

    names = [cookie["name"] for cookie in state["cookies"]]
    assert names == ["nonsession", "ak_bmsc"]


def test_ebay_context_storage_state_keeps_sensor_drops_ad_cookies(
    tmp_path: Path,
) -> None:
    path = tmp_path / "ebay-storage-state.json"
    path.write_text(
        json.dumps(
            {
                "cookies": [
                    {
                        "name": "ebay",
                        "value": "session",
                        "domain": ".ebay.com",
                        "path": "/",
                        "expires": -1,
                    },
                    {
                        "name": "__uzmc",
                        "value": "sensor",
                        "domain": ".ebay.com",
                        "path": "/",
                        "expires": 9_999_999_999,
                    },
                    {
                        "name": "KRTBCOOKIE_1003",
                        "value": "ad",
                        "domain": ".pubmatic.com",
                        "path": "/",
                        "expires": 9_999_999_999,
                    },
                    {
                        "name": "_fbp",
                        "value": "pixel",
                        "domain": ".ebay.com",
                        "path": "/",
                        "expires": 9_999_999_999,
                    },
                ],
                "origins": [
                    {
                        "origin": "https://www.ebay.com",
                        "localStorage": [{"name": "poison", "value": "1"}],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    state = ebay_context_storage_state(path)

    names = [cookie["name"] for cookie in state["cookies"]]
    assert names == ["ebay", "__uzmc"]
    assert state["origins"] == []


def test_replace_context_reuses_owned_browser(monkeypatch) -> None:
    manager = BrowserManager()
    closed: list[str] = []

    class Ctx:
        def close(self) -> None:
            closed.append("context")

    class Owned:
        def close(self) -> None:
            closed.append("browser")

    rebuilt = Ctx()

    def fake_context(profile: str) -> Ctx:
        assert profile == "ebay-public"
        manager._contexts[profile] = rebuilt
        return rebuilt

    owned = Owned()
    manager._contexts["ebay-public"] = Ctx()
    manager._owned_browsers.append(owned)
    monkeypatch.setattr(manager, "context", fake_context)

    result = manager.replace_context("ebay-public")

    assert closed == ["context"]
    assert manager._owned_browsers == [owned]
    assert result is rebuilt
    assert manager._contexts["ebay-public"] is rebuilt


def test_replace_context_does_not_close_borrowed_cdp_context(
    monkeypatch,
) -> None:
    manager = BrowserManager()
    closed: list[str] = []

    class Ctx:
        def close(self) -> None:
            closed.append("context")

    existing = Ctx()
    manager._contexts["ebay-public"] = existing
    manager._borrowed_profiles.add("ebay-public")
    monkeypatch.setattr(manager, "context", lambda profile: existing)

    result = manager.replace_context("ebay-public")

    assert result is existing
    assert closed == []
