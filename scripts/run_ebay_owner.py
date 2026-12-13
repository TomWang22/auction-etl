"""Run the long-lived headed/offscreen eBay Playwright owner."""

from __future__ import annotations

import argparse
import json
import os
import signal
import socketserver
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Mapping

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]

if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))

from playwright.sync_api import (
    Browser,
    BrowserContext,
    Error as PlaywrightError,
    TimeoutError as PlaywrightTimeoutError,
    sync_playwright,
)

from auction_etl.browser.defaults import chrome_window_position_arg
from auction_etl.browser.ebay_cdp import ebay_profile_name
from auction_etl.browser.ebay_owner import (
    OWNER_PROTOCOL_VERSION,
    cdp_endpoint_is_ready,
    cdp_port_is_available,
    owner_cdp_url,
)
from auction_etl.browser.profiles import profile_path
from auction_etl.runtime_authority import (
    LOCAL_DATABASE_TARGET,
    cloud_runtime_detected,
)
from scripts.acquire_ebay_structured import (
    ITEM_LINK_SELECTOR,
    AcquiredPage,
    EbayAccessBlockedError,
    EbayAcquisitionError,
    EbayAuthenticationRequiredError,
    ebay_access_control_reason,
    is_access_block_status,
    is_ebay_generic_error_page,
    is_signin_url,
    require_ebay_url,
)

GOOGLE_CHROME_EXECUTABLE = Path(
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
)


def parse_arguments() -> argparse.Namespace:
    """Parse owner daemon arguments."""

    parser = argparse.ArgumentParser(
        description=(
            "Own one persistent headed eBay Chrome profile and "
            "create a fresh page per acquisition."
        )
    )
    parser.add_argument(
        "--profile-dir",
        type=Path,
        default=profile_path(ebay_profile_name()),
    )
    parser.add_argument(
        "--debug-port",
        type=int,
        default=9223,
    )
    parser.add_argument(
        "--socket-path",
        type=Path,
        required=True,
    )
    return parser.parse_args()


def wait_for_cdp_endpoint(
    endpoint_url: str,
    *,
    timeout_seconds: float = 10.0,
) -> None:
    """Wait until Chrome publishes its loopback DevTools metadata."""

    deadline = time.monotonic() + timeout_seconds

    while True:
        if cdp_endpoint_is_ready(endpoint_url):
            return

        if time.monotonic() >= deadline:
            raise RuntimeError(
                "eBay owner Chrome did not publish a reachable "
                f"CDP endpoint at {endpoint_url}."
            )

        time.sleep(0.1)


def launch_system_chrome(
    *,
    profile_dir: Path,
    debug_port: int,
) -> None:
    """Launch installed Google Chrome without Playwright automation flags.

    Playwright-owned Chrome injects --disable-extensions and other automation
    switches that Akamai scores as a bot, even for a human typing in the
    window. The historical recovery path used ``open -na``.
    """

    if not GOOGLE_CHROME_EXECUTABLE.is_file():
        raise RuntimeError(
            "Installed Google Chrome was not found at "
            f"{GOOGLE_CHROME_EXECUTABLE}."
        )

    command = [
        "open",
        "-na",
        "Google Chrome",
        "--args",
        f"--remote-debugging-port={debug_port}",
        f"--user-data-dir={profile_dir}",
        "--remote-allow-origins=*",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-popup-blocking",
        chrome_window_position_arg(),
        "--window-size=1200,900",
        "--new-window",
        "about:blank",
    ]
    subprocess.run(
        command,
        check=True,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def stop_profile_chrome(profile_dir: Path) -> None:
    """Stop Chrome processes bound to the owned eBay profile."""

    subprocess.run(
        [
            "pkill",
            "-f",
            str(profile_dir),
        ],
        check=False,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def acquire_page_in_context(
    *,
    context: BrowserContext,
    url: str,
    timeout_seconds: float,
    settle_seconds: float,
) -> AcquiredPage:
    """Acquire one eBay page inside the owner's persistent context."""

    requested_url = require_ebay_url(url)

    if timeout_seconds <= 0:
        raise EbayAcquisitionError("Timeout must be greater than zero.")

    if settle_seconds < 0:
        raise EbayAcquisitionError("Settle time must not be negative.")

    timeout_ms = int(timeout_seconds * 1000)
    settle_ms = int(settle_seconds * 1000)
    page = context.new_page()

    try:
        response = page.goto(
            requested_url,
            wait_until="domcontentloaded",
            timeout=timeout_ms,
        )
        http_status = response.status if response is not None else None

        if is_access_block_status(http_status):
            raise EbayAccessBlockedError(
                "eBay rejected the acquisition request "
                f"with HTTP {http_status}."
            )

        page_title = page.title()

        try:
            page_body = page.locator("body").inner_text(
                timeout=min(timeout_ms, 5_000)
            )
        except PlaywrightError:
            page_body = ""

        access_control_reason = ebay_access_control_reason(
            page,
            title=page_title,
            body=page_body,
        )

        if access_control_reason is not None:
            raise EbayAccessBlockedError(
                "eBay access control challenge detected before "
                "result extraction: "
                + access_control_reason
                + "."
            )

        if is_signin_url(page.url):
            raise EbayAuthenticationRequiredError(
                "eBay redirected the acquisition session to sign-in."
            )

        if is_ebay_generic_error_page(title=page_title, body=page_body):
            raise EbayAcquisitionError(
                "eBay returned its generic Error Page for the "
                "configured search URL."
            )

        try:
            page.locator(ITEM_LINK_SELECTOR).first.wait_for(
                state="attached",
                timeout=timeout_ms,
            )
        except PlaywrightTimeoutError as error:
            raise EbayAcquisitionError(
                "Timed out waiting for an eBay item link."
            ) from error

        if settle_ms:
            page.wait_for_timeout(settle_ms)

        final_url = page.url
        final_title = page.title()

        try:
            final_body = page.locator("body").inner_text(
                timeout=min(timeout_ms, 5_000)
            )
        except PlaywrightError:
            final_body = ""

        final_access_control_reason = ebay_access_control_reason(
            page,
            title=final_title,
            body=final_body,
        )

        if final_access_control_reason is not None:
            raise EbayAccessBlockedError(
                "eBay access control challenge detected after "
                "page settlement: "
                + final_access_control_reason
                + "."
            )

        if is_signin_url(final_url):
            raise EbayAuthenticationRequiredError(
                "eBay redirected the acquisition session to sign-in."
            )

        if is_ebay_generic_error_page(
            title=final_title,
            body=final_body,
        ):
            raise EbayAcquisitionError(
                "eBay returned its generic Error Page after page settlement."
            )

        item_link_count = page.locator(ITEM_LINK_SELECTOR).count()

        return AcquiredPage(
            requested_url=requested_url,
            final_url=final_url,
            http_status=http_status,
            item_link_count=item_link_count,
            html=page.content(),
        )
    except (
        EbayAcquisitionError,
        EbayAccessBlockedError,
        EbayAuthenticationRequiredError,
    ):
        raise
    except PlaywrightError as error:
        raise EbayAcquisitionError(
            f"Playwright acquisition failed: {error}"
        ) from error
    finally:
        page.close()


class EbayOwner:
    """Keep one persistent headed Chrome context and mint pages per acquire."""

    def __init__(
        self,
        *,
        context: BrowserContext,
        profile_dir: Path,
        cdp_url: str,
        executable: Path,
        stop_event: threading.Event,
    ) -> None:
        self._context = context
        self._profile_dir = profile_dir
        self._cdp_url = cdp_url
        self._executable = executable
        self._stop_event = stop_event

    def _assert_browser_alive(self) -> None:
        """Require a live persistent context before reusing the owner."""

        try:
            self._context.pages
        except Exception:
            self._stop_event.set()
            raise

        if not cdp_endpoint_is_ready(self._cdp_url):
            self._stop_event.set()
            raise RuntimeError(
                "eBay owner CDP endpoint is unavailable: "
                f"{self._cdp_url}"
            )

    def _health_payload(self) -> dict[str, object]:
        """Return stable metadata for the persistent CDP owner."""

        return {
            "protocol_version": OWNER_PROTOCOL_VERSION,
            "pid": os.getpid(),
            "profile": str(self._profile_dir),
            "cdp_url": self._cdp_url,
            "executable": str(self._executable),
            "headless": False,
            "cdp": True,
        }

    def handle(
        self,
        request: Mapping[str, Any],
    ) -> dict[str, Any]:
        """Handle one versioned owner request."""

        protocol_version = request.get("protocol_version")

        if protocol_version != OWNER_PROTOCOL_VERSION:
            raise RuntimeError(
                "Unsupported eBay owner protocol version: "
                f"{protocol_version!r}"
            )

        command = str(request.get("command", ""))
        payload = request.get("payload", {})

        if not isinstance(payload, dict):
            raise RuntimeError(
                "Owner request payload must be an object."
            )

        if command == "health":
            self._assert_browser_alive()

            return {"ok": True, **self._health_payload()}

        if command == "shutdown":
            self._stop_event.set()

            return {
                "ok": True,
                "exit_code": 0,
                "output": "",
            }

        if command == "acquire_structured":
            return self._acquire_structured(payload)

        raise RuntimeError(
            f"Unsupported eBay owner command: {command}"
        )

    def _acquire_structured(
        self,
        payload: Mapping[str, Any],
    ) -> dict[str, Any]:
        """Acquire one search page through a fresh authenticated context."""

        self._assert_browser_alive()

        url = str(payload.get("url", "")).strip()
        timeout_seconds = float(payload.get("timeout_seconds", 30.0))
        settle_seconds = float(payload.get("settle_seconds", 2.0))
        acquired = acquire_page_in_context(
            context=self._context,
            url=url,
            timeout_seconds=timeout_seconds,
            settle_seconds=settle_seconds,
        )

        return {
            "ok": True,
            "requested_url": acquired.requested_url,
            "final_url": acquired.final_url,
            "http_status": acquired.http_status,
            "item_link_count": acquired.item_link_count,
            "html": acquired.html,
        }


class OwnerServer(socketserver.UnixStreamServer):
    """Sequential Unix server so all Playwright calls stay on the owner thread."""

    allow_reuse_address = False

    def __init__(
        self,
        socket_path: Path,
        owner: EbayOwner,
    ) -> None:
        self.owner = owner
        super().__init__(
            str(socket_path),
            OwnerRequestHandler,
        )


class OwnerRequestHandler(socketserver.StreamRequestHandler):
    """Process one newline-delimited JSON owner request."""

    def handle(self) -> None:
        raw = self.rfile.readline(10 * 1024 * 1024)

        if not raw:
            return

        try:
            request = json.loads(raw.decode("utf-8"))

            if not isinstance(request, dict):
                raise RuntimeError(
                    "Owner request must be a JSON object."
                )

            response = self.server.owner.handle(request)
        except Exception as error:
            response = {
                "ok": False,
                "error": f"{type(error).__name__}: {error}",
            }

        encoded = (
            json.dumps(
                response,
                ensure_ascii=False,
                separators=(",", ":"),
            )
            + "\n"
        ).encode("utf-8")

        self.wfile.write(encoded)
        self.wfile.flush()


def main() -> int:
    """Launch installed Google Chrome and serve local owner jobs over CDP."""

    if cloud_runtime_detected():
        raise RuntimeError(
            "The eBay browser owner may only run on the local machine. "
            "Vercel and Railway must not acquire eBay. "
            f"Local warehouse remains {LOCAL_DATABASE_TARGET}."
        )

    arguments = parse_arguments()
    profile_dir = arguments.profile_dir.expanduser().resolve()
    debug_port = arguments.debug_port
    cdp_url = owner_cdp_url(debug_port)
    socket_path = arguments.socket_path.expanduser().resolve()

    if not cdp_port_is_available(debug_port):
        raise RuntimeError(
            "eBay owner CDP port is already occupied: "
            f"127.0.0.1:{debug_port}"
        )

    profile_dir.mkdir(parents=True, exist_ok=True)
    socket_path.parent.mkdir(parents=True, exist_ok=True)

    if socket_path.exists():
        raise RuntimeError(
            f"Owner socket already exists: {socket_path}"
        )

    stop_event = threading.Event()

    def request_stop(
        _signum: int,
        _frame: object,
    ) -> None:
        stop_event.set()

    signal.signal(signal.SIGTERM, request_stop)
    signal.signal(signal.SIGINT, request_stop)

    browser: Browser | None = None

    with sync_playwright() as playwright:
        launch_system_chrome(
            profile_dir=profile_dir,
            debug_port=debug_port,
        )
        wait_for_cdp_endpoint(cdp_url, timeout_seconds=30.0)
        browser = playwright.chromium.connect_over_cdp(cdp_url)
        contexts = browser.contexts
        if len(contexts) != 1:
            raise RuntimeError(
                "Expected exactly one browser context from eBay CDP; "
                f"found {len(contexts)}."
            )
        context = contexts[0]

        try:
            owner = EbayOwner(
                context=context,
                profile_dir=profile_dir,
                cdp_url=cdp_url,
                executable=GOOGLE_CHROME_EXECUTABLE,
                stop_event=stop_event,
            )

            with OwnerServer(socket_path, owner) as server:
                os.chmod(socket_path, 0o600)
                server.timeout = 0.5

                print("EBAY_OWNER_READY=true", flush=True)
                print(f"EBAY_OWNER_PID={os.getpid()}", flush=True)
                print(f"EBAY_OWNER_PROFILE={profile_dir}", flush=True)
                print(f"EBAY_OWNER_CDP_URL={cdp_url}", flush=True)
                print(f"EBAY_OWNER_SOCKET={socket_path}", flush=True)
                print(
                    f"EBAY_OWNER_EXECUTABLE={GOOGLE_CHROME_EXECUTABLE}",
                    flush=True,
                )
                print("EBAY_OWNER_HEADLESS=false", flush=True)
                print("EBAY_OWNER_CDP=true", flush=True)

                while not stop_event.is_set():
                    server.handle_request()
        finally:
            if browser is not None:
                try:
                    browser.close()
                except Exception:
                    pass
            stop_profile_chrome(profile_dir)
            try:
                socket_path.unlink(missing_ok=True)
            except OSError:
                pass

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
