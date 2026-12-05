import json
import os
import shutil
import socketserver
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from auction_etl.browser.ebay_cdp import (
    DEFAULT_EBAY_PROFILE,
    connect_ebay_cdp_context,
    ebay_cdp_url,
    ebay_profile_name,
    open_ebay_jar_context,
)
from auction_etl.browser.ebay_owner import OWNER_PROTOCOL_VERSION
from auction_etl.browser.manager import (
    BrowserManager,
    ebay_context_storage_state,
    ebay_storage_state_health,
    is_ebay_first_party_cookie_domain,
    is_ebay_storage_profile,
    is_ebay_waf_cookie,
)


@pytest.fixture(autouse=True)
def _no_live_ebay_owner(monkeypatch, tmp_path: Path) -> None:
    """Never discover the operator's real eBay owner from unit tests."""

    monkeypatch.delenv("AUCTION_EBAY_CDP_URL", raising=False)
    monkeypatch.setenv(
        "AUCTION_EBAY_OWNER_SOCKET",
        str(tmp_path / "absent-owner.sock"),
    )


class _FakeOwner:
    """Loopback DevTools endpoint plus a Unix-socket owner health server."""

    def __init__(self, *, health_overrides: dict[str, object] | None = None):
        outer = self

        class DevTools(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802
                body = json.dumps(
                    {"webSocketDebuggerUrl": "ws://127.0.0.1/devtools/browser/x"}
                ).encode("utf-8")
                self.send_response(200 if self.path == "/json/version" else 404)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args) -> None:
                del args

        class Health(socketserver.StreamRequestHandler):
            def handle(self) -> None:
                self.rfile.readline()
                payload = {
                    "ok": True,
                    "protocol_version": OWNER_PROTOCOL_VERSION,
                    "cdp_url": outer.cdp_url,
                    "cdp": True,
                    "headless": False,
                    **(health_overrides or {}),
                }
                self.wfile.write((json.dumps(payload) + "\n").encode("utf-8"))

        self._http = HTTPServer(("127.0.0.1", 0), DevTools)
        self.cdp_url = f"http://127.0.0.1:{self._http.server_address[1]}"
        # AF_UNIX paths must stay short on macOS; pytest tmp_path is too long.
        self._socket_dir = tempfile.mkdtemp(prefix="ebo-")
        self.socket_path = Path(self._socket_dir) / "owner.sock"
        self._unix = socketserver.UnixStreamServer(str(self.socket_path), Health)
        self._threads = [
            threading.Thread(target=server.serve_forever, daemon=True)
            for server in (self._http, self._unix)
        ]

    def __enter__(self) -> "_FakeOwner":
        for thread in self._threads:
            thread.start()
        return self

    def __exit__(self, *args) -> None:
        del args
        for server in (self._http, self._unix):
            server.shutdown()
            server.server_close()
        shutil.rmtree(self._socket_dir, ignore_errors=True)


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


def test_manager_uses_live_owner_cdp_without_exported_env(
    monkeypatch,
    tmp_path: Path,
) -> None:
    """Refresh children never inherit AUCTION_EBAY_CDP_URL; ask the owner."""

    context = object()
    connected: list[str] = []

    class Browser:
        contexts = [context]

    class Chromium:
        def connect_over_cdp(self, endpoint_url: str) -> Browser:
            connected.append(endpoint_url)
            return Browser()

        def launch(self, **options):
            raise AssertionError(f"unexpected jar fallback: {options}")

        def launch_persistent_context(self, **options):
            raise AssertionError(f"unexpected profile launch: {options}")

    class Playwright:
        chromium = Chromium()

        def stop(self) -> None:
            pass

    path = tmp_path / "ebay-storage-state.json"
    _write_healthy_ebay_state(path)
    monkeypatch.setattr(
        "auction_etl.browser.manager.ebay_storage_state_path",
        lambda: path,
    )

    with _FakeOwner() as owner:
        monkeypatch.setenv("AUCTION_EBAY_OWNER_SOCKET", str(owner.socket_path))
        assert "AUCTION_EBAY_CDP_URL" not in os.environ
        manager = BrowserManager()
        manager._playwright = Playwright()

        result = manager.context("ebay-public")
        manager.close()

    assert result is context
    assert connected == [owner.cdp_url]


@pytest.mark.parametrize(
    "overrides",
    (
        {"headless": True},
        {"cdp": False},
        {"protocol_version": OWNER_PROTOCOL_VERSION + 1},
        {"cdp_url": "http://127.0.0.1:1"},
    ),
)
def test_ebay_cdp_url_ignores_unusable_owner(
    monkeypatch,
    overrides: dict[str, object],
) -> None:
    with _FakeOwner(health_overrides=overrides) as owner:
        monkeypatch.setenv("AUCTION_EBAY_OWNER_SOCKET", str(owner.socket_path))
        assert ebay_cdp_url() is None


def test_ebay_cdp_url_without_owner_or_env_is_none() -> None:
    assert ebay_cdp_url() is None


def test_ebay_cdp_url_env_wins_over_owner(monkeypatch) -> None:
    with _FakeOwner() as owner:
        monkeypatch.setenv("AUCTION_EBAY_OWNER_SOCKET", str(owner.socket_path))
        monkeypatch.setenv("AUCTION_EBAY_CDP_URL", "http://127.0.0.1:9223")
        assert ebay_cdp_url() == "http://127.0.0.1:9223"


class _JarBrowser:
    def __init__(self) -> None:
        self.contexts_opened: list[dict[str, object]] = []
        self.closed = False

    def is_connected(self) -> bool:
        return not self.closed

    def new_context(self, **options):
        self.contexts_opened.append(options)

        class Context:
            def close(self) -> None:
                pass

        return Context()

    def close(self) -> None:
        self.closed = True


def test_manager_jar_fallback_never_touches_persistent_profile(
    monkeypatch,
    tmp_path: Path,
) -> None:
    path = tmp_path / "ebay-storage-state.json"
    _write_healthy_ebay_state(path)
    launched: list[dict[str, object]] = []
    browser = _JarBrowser()

    class Chromium:
        def launch(self, **options):
            launched.append(options)
            return browser

        def launch_persistent_context(self, **options):
            raise AssertionError(f"jar must not load the profile: {options}")

    class Playwright:
        chromium = Chromium()

        def stop(self) -> None:
            pass

    monkeypatch.setenv("AUCTION_BROWSER_PROFILE_ROOT", str(tmp_path / "profiles"))
    monkeypatch.setattr(
        "auction_etl.browser.manager.ebay_storage_state_path",
        lambda: path,
    )
    manager = BrowserManager()
    manager._playwright = Playwright()

    first = manager.context("ebay-public")
    rebuilt = manager.replace_context("ebay-public")
    manager.close()

    assert first is not rebuilt
    assert len(launched) == 1
    assert launched[0]["headless"] is False
    assert launched[0]["channel"] == "chrome"
    assert "user_data_dir" not in launched[0]
    assert len(browser.contexts_opened) == 2
    for options in browser.contexts_opened:
        assert {cookie["name"] for cookie in options["storage_state"]["cookies"]} == {
            "_abck",
            "ak_bmsc",
            "bm_sz",
            "bm_sv",
        }
    assert browser.closed is True
    assert not (tmp_path / "profiles" / DEFAULT_EBAY_PROFILE).exists()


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
        def launch(self, **options):
            raise AssertionError(f"unexpected fallback launch: {options}")

        def launch_persistent_context(self, **options):
            raise AssertionError(f"unexpected fallback launch: {options}")

    class Playwright:
        chromium = Chromium()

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


def test_open_ebay_jar_context_launches_ephemeral_headed_browser() -> None:
    launched: list[dict[str, object]] = []
    browser = _JarBrowser()

    class Chromium:
        def launch(self, **options):
            launched.append(options)
            return browser

        def launch_persistent_context(self, **options):
            raise AssertionError(f"jar must not load the profile: {options}")

    class Playwright:
        chromium = Chromium()

    storage_state = {
        "cookies": [{"name": "ebay", "value": "session"}],
        "origins": [],
    }

    context, result_browser = open_ebay_jar_context(
        Playwright(),
        headless=False,
        launch_options={"channel": "chrome"},
        context_options={"locale": "en-US"},
        storage_state=storage_state,
    )

    assert launched == [{"channel": "chrome", "headless": False}]
    assert browser.contexts_opened == [
        {"locale": "en-US", "storage_state": storage_state}
    ]
    assert result_browser is browser
    assert context is not None


def test_open_ebay_jar_context_reuses_connected_browser() -> None:
    browser = _JarBrowser()

    class Chromium:
        def launch(self, **options):
            raise AssertionError(f"unexpected relaunch: {options}")

    class Playwright:
        chromium = Chromium()

    _, result_browser = open_ebay_jar_context(
        Playwright(),
        headless=False,
        launch_options={},
        context_options={},
        storage_state={"cookies": [], "origins": []},
        browser=browser,
    )

    assert result_browser is browser
    assert len(browser.contexts_opened) == 1


def test_open_ebay_jar_context_rejects_headless() -> None:
    class Chromium:
        def launch(self, **options):
            raise AssertionError(f"unexpected fallback launch: {options}")

    class Playwright:
        chromium = Chromium()

    with pytest.raises(
        ValueError,
        match="eBay jar fallback must be headed",
    ):
        open_ebay_jar_context(
            Playwright(),
            headless=True,
            launch_options={},
            context_options={},
            storage_state={"cookies": [], "origins": []},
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
