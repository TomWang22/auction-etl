import json
import os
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


def _write_healthy_ebay_state(path: Path) -> None:
    path.write_text(
        json.dumps(
            {
                "cookies": [
                    {
                        "name": name,
                        "value": "live",
                        "domain": ".ebay.com",
                        "path": "/",
                        "expires": 9_999_999_999,
                    }
                    for name in ("_abck", "ak_bmsc", "bm_sz", "bm_sv")
                ],
                "origins": [],
            }
        ),
        encoding="utf-8",
    )


def test_manager_prefers_live_ebay_cdp(monkeypatch, tmp_path: Path) -> None:
    closed: list[str] = []
    stopped: list[str] = []

    class Context:
        def close(self) -> None:
            closed.append("context")

    context = Context()

    class Browser:
        contexts = [context]

    class Chromium:
        def connect_over_cdp(self, endpoint_url: str) -> Browser:
            assert endpoint_url == "http://127.0.0.1:9223"
            return Browser()

        def launch_persistent_context(self, **options):
            raise AssertionError(f"unexpected fallback launch: {options}")

    class Playwright:
        chromium = Chromium()

        def stop(self) -> None:
            stopped.append("playwright")

    monkeypatch.setenv("AUCTION_EBAY_CDP_URL", "http://127.0.0.1:9223")
    monkeypatch.setenv("AUCTION_BROWSER_PROFILE_ROOT", str(tmp_path / "profiles"))
    manager = BrowserManager()
    manager._playwright = Playwright()

    result = manager.context("ebay-public")
    manager.close()

    assert result is context
    assert closed == []
    assert stopped == ["playwright"]


def test_manager_uses_healthy_jar_without_cdp(
    monkeypatch,
    tmp_path: Path,
) -> None:
    path = tmp_path / "ebay-storage-state.json"
    _write_healthy_ebay_state(path)
    launched: list[dict[str, object]] = []
    added: list[list[dict[str, object]]] = []

    class Context:
        def add_cookies(self, cookies) -> None:
            added.append(cookies)

    context = Context()

    class Chromium:
        def launch_persistent_context(self, **options):
            launched.append(options)
            return context

    class Playwright:
        chromium = Chromium()

    monkeypatch.delenv("AUCTION_EBAY_CDP_URL", raising=False)
    monkeypatch.setenv("AUCTION_BROWSER_PROFILE_ROOT", str(tmp_path / "profiles"))
    monkeypatch.setattr(
        "auction_etl.browser.manager.ebay_storage_state_path",
        lambda: path,
    )
    manager = BrowserManager()
    manager._playwright = Playwright()

    result = manager.context("ebay-public")

    assert result is context
    assert len(launched) == 1
    assert added and {cookie["name"] for cookie in added[0]} == {
        "_abck",
        "ak_bmsc",
        "bm_sz",
        "bm_sv",
    }


@pytest.mark.parametrize("jar_kind", ("stale", "corrupt", "invalid_cookie"))
def test_manager_rejects_unusable_jar_without_cdp(
    monkeypatch,
    tmp_path: Path,
    jar_kind: str,
) -> None:
    path = tmp_path / "ebay-storage-state.json"
    if jar_kind == "stale":
        _write_healthy_ebay_state(path)
        os.utime(path, (1, 1))
    elif jar_kind == "invalid_cookie":
        _write_healthy_ebay_state(path)
        payload = json.loads(path.read_text(encoding="utf-8"))
        payload["cookies"][0]["value"] = ""
        path.write_text(json.dumps(payload), encoding="utf-8")
    else:
        path.write_text("{not-json", encoding="utf-8")

    class Chromium:
        def launch_persistent_context(self, **options):
            raise AssertionError(f"unexpected fallback launch: {options}")

    class Playwright:
        chromium = Chromium()

    monkeypatch.delenv("AUCTION_EBAY_CDP_URL", raising=False)
    monkeypatch.setenv("AUCTION_BROWSER_PROFILE_ROOT", str(tmp_path / "profiles"))
    monkeypatch.setattr(
        "auction_etl.browser.manager.ebay_storage_state_path",
        lambda: path,
    )
    manager = BrowserManager()
    manager._playwright = Playwright()

    with pytest.raises(
        RuntimeError,
        match="eBay browser is unavailable: start ensure_ebay_owner.py",
    ):
        manager.context("ebay-public")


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


def test_ebay_storage_state_health_rejects_non_ebay_critical_cookies(
    tmp_path: Path,
) -> None:
    path = tmp_path / "ebay-storage-state.json"
    _write_healthy_ebay_state(path)
    payload = json.loads(path.read_text(encoding="utf-8"))
    for cookie in payload["cookies"]:
        cookie["domain"] = ".example.com"
    path.write_text(json.dumps(payload), encoding="utf-8")

    health = ebay_storage_state_health(path)

    assert health["healthy"] is False
    assert health["live_sensors"] == []
    assert health["missing_critical"] == [
        "_abck",
        "ak_bmsc",
        "bm_sz",
        "bm_sv",
    ]


def test_ebay_storage_state_health_requires_all_live_critical_cookies(
    tmp_path: Path,
) -> None:
    path = tmp_path / "ebay-storage-state.json"
    _write_healthy_ebay_state(path)
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["cookies"][-1]["expires"] = 1
    path.write_text(json.dumps(payload), encoding="utf-8")

    health = ebay_storage_state_health(path, now=1_000.0)

    assert health["healthy"] is False
    assert health["missing_critical"] == ["bm_sv"]
    assert health["expired_sensors"] == ["bm_sv"]


@pytest.mark.parametrize(
    ("field", "value"),
    (
        ("value", ""),
        ("path", ""),
        ("path", "relative"),
    ),
)
def test_ebay_storage_state_health_rejects_malformed_critical_cookie(
    tmp_path: Path,
    field: str,
    value: str,
) -> None:
    path = tmp_path / "ebay-storage-state.json"
    _write_healthy_ebay_state(path)
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["cookies"][0][field] = value
    path.write_text(json.dumps(payload), encoding="utf-8")

    health = ebay_storage_state_health(path)

    assert health["healthy"] is False
    assert health["missing_critical"] == ["_abck"]
    assert health["invalid_sensors"] == ["_abck"]


def test_ebay_storage_state_health_rejects_stale_or_corrupt_jar(
    tmp_path: Path,
) -> None:
    stale = tmp_path / "stale.json"
    _write_healthy_ebay_state(stale)
    os.utime(stale, (1, 1))

    stale_health = ebay_storage_state_health(stale, now=90_001.0)

    assert stale_health["healthy"] is False
    assert stale_health["age_hours"] == pytest.approx(25.0)
    assert stale_health["error"] == "stale"

    corrupt = tmp_path / "corrupt.json"
    corrupt.write_text("{not-json", encoding="utf-8")

    corrupt_health = ebay_storage_state_health(corrupt)

    assert corrupt_health["healthy"] is False
    assert corrupt_health["error"] == "invalid_json"


def test_ebay_storage_state_health_normalizes_unreadable_jar(
    monkeypatch,
    tmp_path: Path,
) -> None:
    path = tmp_path / "unreadable.json"
    path.write_text("{}", encoding="utf-8")

    def unreadable(*args, **kwargs):
        del args, kwargs
        raise OSError("permission denied")

    monkeypatch.setattr(Path, "read_text", unreadable)

    health = ebay_storage_state_health(path)

    assert health["healthy"] is False
    assert health["error"] == "unreadable"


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
