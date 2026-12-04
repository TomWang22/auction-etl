"""Offline regression checks for the local headed eBay browser owner."""

from __future__ import annotations

import os
import threading
from pathlib import Path

import pytest

from auction_etl.browser.ebay_owner import (
    OWNER_PROTOCOL_VERSION,
    forwarded_environment,
    owner_cdp_url,
)
from scripts import run_ebay_owner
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


def test_owner_cdp_url_uses_loopback_and_validates_port() -> None:
    assert owner_cdp_url() == "http://127.0.0.1:9223"

    with pytest.raises(ValueError, match="between 1 and 65535"):
        owner_cdp_url(0)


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
