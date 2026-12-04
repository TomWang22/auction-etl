"""Offline regression checks for the local headed eBay browser owner."""

from __future__ import annotations

import argparse
import json
import os
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from auction_etl.browser.ebay_owner import (
    OWNER_PROTOCOL_VERSION,
    cdp_port_is_available,
    cdp_endpoint_is_ready,
    forwarded_environment,
    owner_cdp_url,
)
from scripts import ensure_ebay_owner, run_ebay_owner
from scripts.ensure_ebay_owner import owner_process_environment


ROOT = Path(__file__).resolve().parents[1]


def test_forwarded_environment_keeps_local_ebay_state() -> None:
    environment = {
        "DATABASE_URL": "postgresql://example",
        "AUCTION_LOCAL_EBAY_STATE_FILE": "/tmp/ebay-state.json",
        "AUCTION_EBAY_OWNER_SOCKET": "/tmp/ebay-owner.sock",
        "AUCTION_EBAY_LOCAL_AUTO_HANDOFF": "1",
        "UNRELATED_SECRET": "do-not-forward",
    }

    assert forwarded_environment(environment) == {
        "DATABASE_URL": "postgresql://example",
        "AUCTION_LOCAL_EBAY_STATE_FILE": "/tmp/ebay-state.json",
        "AUCTION_EBAY_LOCAL_AUTO_HANDOFF": "1",
    }


def test_owner_server_uses_persistent_cdp_chrome() -> None:
    source = (
        ROOT
        / "scripts"
        / "run_ebay_owner.py"
    ).read_text(
        encoding="utf-8"
    )

    assert "connect_over_cdp" not in source
    assert "--remote-debugging-port=" in source
    assert "launch_persistent_context" in source
    assert 'channel="chrome"' in source
    assert "headless=False" in source
    assert '"cdp": True' in source or "EBAY_OWNER_CDP=true" in source
    assert "ignore_default_args" in source
    assert "LOCAL_CHROME_IGNORE_DEFAULT_ARGS" in source
    assert "chrome_launch_window_args" in source
    assert "--window-position=80,80" not in source
    assert "--window-position=-32000,-32000" not in source
    assert "browser.new_context(" not in source
    assert "stealth" not in source.casefold()
    assert "captcha" not in source.casefold()
    assert "retry" not in source.casefold()


def test_owner_health_and_acquire_use_persistent_context(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    class Context:
        pages: list[object] = []

    context = Context()
    acquired_contexts: list[object] = []

    def fake_acquire_page_in_context(**arguments: object):
        acquired_contexts.append(arguments["context"])
        return run_ebay_owner.AcquiredPage(
            requested_url=str(arguments["url"]),
            final_url=str(arguments["url"]),
            http_status=200,
            item_link_count=4,
            html="<html></html>",
        )

    monkeypatch.setattr(
        run_ebay_owner,
        "acquire_page_in_context",
        fake_acquire_page_in_context,
    )
    monkeypatch.setattr(
        run_ebay_owner,
        "cdp_endpoint_is_ready",
        lambda _url: True,
    )
    owner = run_ebay_owner.EbayOwner(
        context=context,
        profile_dir=tmp_path,
        cdp_url="http://127.0.0.1:9223",
        executable=Path("/Applications/Google Chrome"),
        stop_event=threading.Event(),
    )

    assert owner.handle(
        {
            "protocol_version": OWNER_PROTOCOL_VERSION,
            "command": "health",
        }
    ) == {
        "ok": True,
        "protocol_version": OWNER_PROTOCOL_VERSION,
        "pid": os.getpid(),
        "profile": str(tmp_path),
        "cdp_url": "http://127.0.0.1:9223",
        "executable": "/Applications/Google Chrome",
        "headless": False,
        "cdp": True,
    }

    response = owner.handle(
        {
            "protocol_version": OWNER_PROTOCOL_VERSION,
            "command": "acquire_structured",
            "payload": {
                "url": "https://www.ebay.com/sch/i.html?_nkw=records",
            },
        }
    )

    assert acquired_contexts == [context]
    assert response["item_link_count"] == 4


def test_owner_health_rejects_an_unreachable_cdp_endpoint(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    class Context:
        pages: list[object] = []

    monkeypatch.setattr(
        run_ebay_owner,
        "cdp_endpoint_is_ready",
        lambda _url: False,
    )
    stop_event = threading.Event()
    owner = run_ebay_owner.EbayOwner(
        context=Context(),
        profile_dir=tmp_path,
        cdp_url="http://127.0.0.1:9223",
        executable=Path("/Applications/Google Chrome"),
        stop_event=stop_event,
    )

    with pytest.raises(RuntimeError, match="CDP endpoint is unavailable"):
        owner.handle(
            {
                "protocol_version": OWNER_PROTOCOL_VERSION,
                "command": "health",
            }
        )

    assert stop_event.is_set()


def test_owner_cdp_url_uses_loopback_and_validates_port() -> None:
    assert owner_cdp_url() == "http://127.0.0.1:9223"
    assert cdp_endpoint_is_ready("https://example.com:9223") is False

    with pytest.raises(ValueError, match="between 1 and 65535"):
        owner_cdp_url(0)


def test_cdp_readiness_probe_requires_devtools_version_response() -> None:
    requested_paths: list[str] = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            requested_paths.append(self.path)
            body = json.dumps(
                {
                    "Browser": "Chrome/131",
                    "webSocketDebuggerUrl": (
                        "ws://127.0.0.1/devtools/browser/example"
                    ),
                }
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, _format: str, *args: object) -> None:
            del args

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever)
    thread.start()

    try:
        host, port = server.server_address
        assert cdp_endpoint_is_ready(f"http://{host}:{port}") is True
        assert requested_paths == ["/json/version"]
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def test_owner_rejects_an_occupied_cdp_port_before_launch(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        debug_port = int(listener.getsockname()[1])

        monkeypatch.setattr(
            run_ebay_owner,
            "parse_arguments",
            lambda: argparse.Namespace(
                profile_dir=tmp_path / "profile",
                debug_port=debug_port,
                socket_path=tmp_path / "owner.sock",
            ),
        )
        monkeypatch.setattr(
            run_ebay_owner,
            "cloud_runtime_detected",
            lambda: False,
        )
        monkeypatch.setattr(
            run_ebay_owner,
            "sync_playwright",
            lambda: pytest.fail(
                "Chrome launch attempted with an occupied CDP port."
            ),
        )

        assert cdp_port_is_available(debug_port) is False

        with pytest.raises(RuntimeError, match="already occupied"):
            run_ebay_owner.main()


def test_ensure_reuses_healthy_cdp_owner_without_storage_state(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    profile_dir = tmp_path / "profile"
    socket_path = tmp_path / "owner.sock"
    cdp_url = owner_cdp_url()
    payload = {
        "protocol_version": OWNER_PROTOCOL_VERSION,
        "pid": 123,
        "profile": str(profile_dir.resolve()),
        "cdp_url": cdp_url,
        "executable": "/Applications/Google Chrome",
        "headless": False,
        "cdp": True,
    }

    monkeypatch.setattr(
        ensure_ebay_owner,
        "parse_arguments",
        lambda: argparse.Namespace(
            storage_state=tmp_path / "missing-state.json",
            socket_path=socket_path,
            profile_dir=profile_dir,
            debug_port=9223,
            timeout_seconds=1.0,
            background=True,
        ),
    )
    monkeypatch.setattr(
        ensure_ebay_owner,
        "cloud_runtime_detected",
        lambda: False,
    )
    monkeypatch.setattr(
        ensure_ebay_owner,
        "owner_health",
        lambda _path: payload,
    )
    monkeypatch.setattr(
        ensure_ebay_owner,
        "cdp_endpoint_is_ready",
        lambda _url: True,
    )
    monkeypatch.setattr(
        ensure_ebay_owner.subprocess,
        "Popen",
        lambda *args, **kwargs: pytest.fail(
            f"healthy owner unexpectedly relaunched: {args}, {kwargs}"
        ),
    )

    assert ensure_ebay_owner._main_once() == 0


def test_ensure_rejects_owner_with_unreachable_cdp(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    profile_dir = tmp_path / "profile"
    cdp_url = owner_cdp_url()
    payload = {
        "protocol_version": OWNER_PROTOCOL_VERSION,
        "profile": str(profile_dir.resolve()),
        "cdp_url": cdp_url,
        "headless": False,
        "cdp": True,
    }

    monkeypatch.setattr(
        ensure_ebay_owner,
        "parse_arguments",
        lambda: argparse.Namespace(
            storage_state=None,
            socket_path=tmp_path / "owner.sock",
            profile_dir=profile_dir,
            debug_port=9223,
            timeout_seconds=1.0,
            background=True,
        ),
    )
    monkeypatch.setattr(
        ensure_ebay_owner,
        "cloud_runtime_detected",
        lambda: False,
    )
    monkeypatch.setattr(
        ensure_ebay_owner,
        "owner_health",
        lambda _path: payload,
    )
    monkeypatch.setattr(
        ensure_ebay_owner,
        "cdp_endpoint_is_ready",
        lambda _url: False,
    )

    with pytest.raises(RuntimeError, match="CDP endpoint is unavailable"):
        ensure_ebay_owner._main_once()


def test_owner_protocol_is_high_level_only() -> None:
    source = (
        ROOT
        / "scripts"
        / "run_ebay_owner.py"
    ).read_text(
        encoding="utf-8"
    )

    for command in (
        "health",
        "acquire_structured",
        "shutdown",
    ):
        assert command in source

    assert "remote_locator" not in source
    assert "remote_page" not in source


def test_ensure_owner_rejects_cloud_and_daemonizes() -> None:
    source = (
        ROOT
        / "scripts"
        / "ensure_ebay_owner.py"
    ).read_text(
        encoding="utf-8"
    )

    assert "cloud_runtime_detected" in source
    assert "--background" in source
    assert "start_new_session=True" in source
    assert "connect_over_cdp" not in source
    assert 'environment["AUCTION_EBAY_CDP_URL"]' in source
    assert 'environment["AUCTION_EBAY_PROFILE"]' in source
    assert 'existing.get("cdp") is not True' in source
    assert "RAILWAY" in source or "cloud_runtime_detected" in source


def test_owner_process_environment_drops_ambient_database_configuration() -> None:
    environment = {
        "DATABASE_URL": "postgresql://auction:secret@127.0.0.1/db",
        "AUCTION_EXPECTED_DATABASE_NAME": "auction_warehouse",
        "AUCTION_EXPECTED_DATABASE_USER": "auction",
        "PGHOST": "127.0.0.1",
        "PGPORT": "5544",
        "PGUSER": "auction",
        "PGPASSWORD": "secret",
        "AUCTION_LOCAL_EBAY_STATE_FILE": "/tmp/ebay-state.json",
        "PLAYWRIGHT_BROWSERS_PATH": "/tmp/playwright",
        "PATH": "/usr/bin:/bin",
        "HOME": "/Users/example",
    }

    assert owner_process_environment(
        environment
    ) == {
        "AUCTION_LOCAL_EBAY_STATE_FILE": "/tmp/ebay-state.json",
        "PLAYWRIGHT_BROWSERS_PATH": "/tmp/playwright",
        "PATH": "/usr/bin:/bin",
        "HOME": "/Users/example",
    }


def test_acquire_script_can_use_owner_socket_without_launching_chromium() -> None:
    source = (
        ROOT
        / "scripts"
        / "acquire_ebay_structured.py"
    ).read_text(
        encoding="utf-8"
    )

    assert "--owner-socket" in source
    assert "acquire_page_via_owner" in source
    assert "cloud_runtime_detected" in source
    assert "stealth" not in source.casefold()
    assert "crawl_ebay_sources.py" not in source
