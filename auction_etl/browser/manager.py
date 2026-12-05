from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

from playwright.sync_api import BrowserContext, Playwright, sync_playwright

from auction_etl.browser.defaults import (
    CHANNEL,
    COLOR_SCHEME,
    HEADLESS,
    LOCAL_CHROME_IGNORE_DEFAULT_ARGS,
    LOCALE,
    TIMEZONE,
    USER_AGENT,
    VIEWPORT,
    chrome_launch_window_args,
)
from auction_etl.browser.profiles import profile_path
from auction_etl.browser.buyee_cdp import (
    buyee_cdp_url,
    buyee_profile_name,
    connect_buyee_cdp_context,
)
from auction_etl.browser.ebay_cdp import (
    connect_ebay_cdp_context,
    ebay_cdp_url,
    open_ebay_jar_context,
)


VISIBLE_CHROME_ARGS = chrome_launch_window_args()
EBAY_STORAGE_STATE_ENV = "AUCTION_LOCAL_EBAY_STATE_FILE"
DEFAULT_EBAY_STORAGE_STATE = (
    Path.home() / ".auction-etl" / "private" / "ebay-storage-state.json"
)
EBAY_HOME_URL = "https://www.ebay.com/"
EBAY_SENSOR_COOKIE_NAMES = frozenset(
    {
        "_abck",
        "ak_bmsc",
        "bm_lso",
        "bm_s",
        "bm_so",
        "bm_sv",
        "bm_sz",
        "tmx_guid",
        "thx_guid",
        "__ssds",
    }
)
EBAY_SENSOR_COOKIE_PREFIXES = (
    "bm_",
    "__uzm",
    "__ssuz",
)
EBAY_CRITICAL_SENSOR_COOKIE_NAMES = (
    "_abck",
    "ak_bmsc",
    "bm_sz",
    "bm_sv",
)
EBAY_STORAGE_STATE_MAX_AGE_HOURS = 24.0
EBAY_SESSION_COOKIE_NAMES = frozenset(
    {
        "ebay",
        "ebaysid",
        "nonsession",
        "dp1",
        "ds2",
        "s",
        "ns1",
        "cid",
        "totp",
        "shs",
    }
)


def is_ebay_storage_profile(profile: str) -> bool:
    """Return whether this profile loads eBay from a storage-state jar."""
    name = profile.strip().casefold()
    return name.startswith("ebay") or name in {"ebay-public"}


def is_ebay_waf_cookie(name: str) -> bool:
    """Return whether this cookie is an Akamai/Incapsula/ThreatMetrix stamp."""
    folded = name.strip().casefold()
    if folded in {
        item.casefold()
        for item in EBAY_SENSOR_COOKIE_NAMES
    }:
        return True
    return any(
        folded.startswith(prefix)
        for prefix in EBAY_SENSOR_COOKIE_PREFIXES
    )


def is_ebay_first_party_cookie_domain(domain: str) -> bool:
    """Return whether this cookie belongs on ebay.com itself."""
    host = domain.strip().lstrip(".").casefold()
    return host == "ebay.com" or host.endswith(".ebay.com")


def ebay_storage_state_path() -> Path | None:
    """Return the local eBay cookie jar used by the headed owner."""
    configured = os.environ.get(EBAY_STORAGE_STATE_ENV, "").strip()
    path = (
        Path(configured).expanduser()
        if configured
        else DEFAULT_EBAY_STORAGE_STATE
    )
    if path.is_file():
        return path
    return None


def ebay_storage_state_health(
    path: Path,
    *,
    now: float | None = None,
) -> dict[str, Any]:
    """Summarize whether the operator jar still has live Akamai sensors.

    Sold-search 403 with the orange-jacket Error Page usually means this jar
    is stale: `_abck` / `bm_*` missing or expired after ~1 day.
    """

    clock = time.time() if now is None else now
    age_hours: float | None = None
    try:
        age_hours = max(0.0, (clock - path.stat().st_mtime) / 3600.0)
    except OSError:
        return {
            "path": str(path),
            "healthy": False,
            "live_sensors": [],
            "expired_sensors": [],
            "invalid_sensors": [],
            "missing_critical": list(EBAY_CRITICAL_SENSOR_COOKIE_NAMES),
            "age_hours": None,
            "error": "unreadable",
        }

    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except OSError:
        return {
            "path": str(path),
            "healthy": False,
            "live_sensors": [],
            "expired_sensors": [],
            "invalid_sensors": [],
            "missing_critical": list(EBAY_CRITICAL_SENSOR_COOKIE_NAMES),
            "age_hours": age_hours,
            "error": "unreadable",
        }
    except (json.JSONDecodeError, UnicodeError):
        return {
            "path": str(path),
            "healthy": False,
            "live_sensors": [],
            "expired_sensors": [],
            "invalid_sensors": [],
            "missing_critical": list(EBAY_CRITICAL_SENSOR_COOKIE_NAMES),
            "age_hours": age_hours,
            "error": "invalid_json",
        }

    if not isinstance(payload, dict):
        payload = {}
    cookies = payload.get("cookies")
    if not isinstance(cookies, list):
        cookies = []
    live_sensors: list[str] = []
    expired_sensors: list[str] = []
    invalid_sensors: list[str] = []
    for cookie in cookies:
        if not isinstance(cookie, dict):
            continue
        name = str(cookie.get("name") or "")
        domain = str(cookie.get("domain") or "")
        if not is_ebay_first_party_cookie_domain(domain):
            continue
        if not is_ebay_waf_cookie(name):
            continue
        value = cookie.get("value")
        cookie_path = cookie.get("path")
        if (
            not isinstance(value, str)
            or not value
            or not isinstance(cookie_path, str)
            or not cookie_path.startswith("/")
        ):
            invalid_sensors.append(name)
            continue
        expires = cookie.get("expires")
        if (
            isinstance(expires, (int, float))
            and 0 < expires < clock
        ):
            expired_sensors.append(name)
            continue
        live_sensors.append(name)
    live_names = {name.casefold() for name in live_sensors}
    missing_critical = [
        name
        for name in EBAY_CRITICAL_SENSOR_COOKIE_NAMES
        if name not in live_names
    ]
    stale = age_hours > EBAY_STORAGE_STATE_MAX_AGE_HOURS
    healthy = not stale and not missing_critical and not invalid_sensors
    error: str | None = None
    if stale:
        error = "stale"
    elif invalid_sensors:
        error = "invalid_cookie"
    elif missing_critical:
        error = "missing_critical"
    return {
        "path": str(path),
        "healthy": healthy,
        "live_sensors": sorted(set(live_sensors)),
        "expired_sensors": sorted(set(expired_sensors)),
        "invalid_sensors": sorted(set(invalid_sensors)),
        "missing_critical": missing_critical,
        "age_hours": age_hours,
        "error": error,
    }


def ebay_context_storage_state(path: Path) -> dict[str, Any]:
    """Load the operator jar for headed sold-search.

    Keep first-party session *and* Akamai sensor cookies from a fresh export.
    Stripping sensors caused immediate sold-search 403 while homepage still
    worked. Still drop third-party/ad cookies, expired cookies, and origins.
    """
    payload = json.loads(path.read_text(encoding="utf-8"))
    cookies = payload.get("cookies")
    if not isinstance(cookies, list):
        return payload

    now = time.time()
    kept: list[dict[str, Any]] = []
    kept_sensor = 0
    dropped_expired = 0
    dropped_third_party = 0

    session_names = {
        item.casefold() for item in EBAY_SESSION_COOKIE_NAMES
    }

    for cookie in cookies:
        if not isinstance(cookie, dict):
            continue
        name = str(cookie.get("name") or "")
        domain = str(cookie.get("domain") or "")
        folded = name.strip().casefold()
        is_session = folded in session_names
        is_sensor = is_ebay_waf_cookie(name)
        if not is_ebay_first_party_cookie_domain(domain):
            dropped_third_party += 1
            continue
        if not is_session and not is_sensor:
            dropped_third_party += 1
            continue
        expires = cookie.get("expires")
        if (
            isinstance(expires, (int, float))
            and 0 < expires < now
        ):
            dropped_expired += 1
            continue
        if is_sensor:
            kept_sensor += 1
        kept.append(cookie)

    health = ebay_storage_state_health(path, now=now)
    print(
        "AUCTION_BROWSER_EBAY_STATE "
        f"kept={len(kept)} "
        f"sensor_kept={kept_sensor} "
        f"third_party_dropped={dropped_third_party} "
        f"expired_dropped={dropped_expired}",
        flush=True,
    )
    if not health["healthy"]:
        age = health.get("age_hours")
        age_part = (
            f" age_hours={age:.1f}"
            if isinstance(age, (int, float))
            else ""
        )
        print(
            "AUCTION_BROWSER_EBAY_STATE_STALE"
            f"{age_part} "
            f"missing_critical={','.join(health['missing_critical']) or '-'} "
            f"expired_sensors={','.join(health['expired_sensors']) or '-'} "
            "hint=AUCTION_CHROME_VISIBLE=1 .venv/bin/python "
            "scripts/export_ebay_storage_state.py",
            flush=True,
        )
    return {
        **payload,
        "cookies": kept,
        "origins": [],
    }


def warmup_ebay_home(context: BrowserContext) -> None:
    """No-op: homepage warmup currently poisons sold-search (Akamai 403)."""
    del context
    print(
        "AUCTION_BROWSER_EBAY_HOME warmup=skip reason=sold_search_poison",
        flush=True,
    )


def prepare_ebay_search_tab(page: Any, *, page_number: int | None = None) -> None:
    """Skip ebay.com handshake before sold-search.

    As of 2026-11-22, navigating homepage then sold-search with a fresh jar
    returns Akamai Error Page 403; cold sold-search on the same jar returns
    200 with listings. Keep the hook so call sites stay stable.
    """
    del page
    suffix = (
        f" page={page_number}"
        if page_number is not None
        else ""
    )
    print(
        f"AUCTION_BROWSER_EBAY_HOME warmup=skip{suffix} "
        "reason=sold_search_poison",
        flush=True,
    )


class BrowserManager:
    def __init__(self) -> None:
        self._playwright: Playwright | None = None
        self._contexts: dict[str, BrowserContext] = {}
        self._borrowed_profiles: set[str] = set()
        self._cdp_browsers: dict[str, object] = {}
        self._owned_browsers: list[object] = []

    def context(self, profile: str = "anonymous") -> BrowserContext:
        if profile in self._contexts:
            return self._contexts[profile]

        if self._playwright is None:
            self._playwright = sync_playwright().start()

        cdp_url = buyee_cdp_url()

        if (
            cdp_url is not None
            and profile == buyee_profile_name()
        ):
            cdp_browser, context = connect_buyee_cdp_context(
                self._playwright,
                cdp_url,
            )

            self._cdp_browsers[profile] = cdp_browser
            self._borrowed_profiles.add(profile)
            self._contexts[profile] = context

            return context

        launch_options: dict[str, Any] = {
            "channel": CHANNEL if CHANNEL is not None else "chrome",
            "args": list(VISIBLE_CHROME_ARGS),
            "ignore_default_args": list(
                LOCAL_CHROME_IGNORE_DEFAULT_ARGS
            ),
        }
        context_options: dict[str, Any] = {
            "viewport": VIEWPORT,
            "locale": LOCALE,
            "timezone_id": TIMEZONE,
            "color_scheme": COLOR_SCHEME,
        }

        if USER_AGENT is not None:
            context_options["user_agent"] = USER_AGENT

        if (
            profile != buyee_profile_name()
            and is_ebay_storage_profile(profile)
        ):
            return self._ebay_context(
                profile,
                launch_options=launch_options,
                context_options=context_options,
            )

        context = self._playwright.chromium.launch_persistent_context(
            user_data_dir=str(profile_path(profile)),
            headless=HEADLESS,
            **launch_options,
            **context_options,
        )

        self._contexts[profile] = context

        return context

    def _ebay_context(
        self,
        profile: str,
        *,
        launch_options: dict[str, Any],
        context_options: dict[str, Any],
    ) -> BrowserContext:
        """Borrow the live eBay owner over CDP, else an ephemeral jar context."""

        assert self._playwright is not None

        ebay_cdp = ebay_cdp_url()
        if ebay_cdp is not None:
            cdp_browser, context = connect_ebay_cdp_context(
                self._playwright,
                ebay_cdp,
            )
            self._cdp_browsers[profile] = cdp_browser
            self._borrowed_profiles.add(profile)
            self._contexts[profile] = context
            print(
                "AUCTION_BROWSER_EBAY cdp=true "
                "storage_state=false "
                f"profile={profile}",
                flush=True,
            )
            return context

        ebay_state = ebay_storage_state_path()
        storage_state: dict[str, Any] | None = None
        if ebay_state is not None:
            health = ebay_storage_state_health(ebay_state)
            if health["healthy"]:
                try:
                    storage_state = ebay_context_storage_state(ebay_state)
                except (
                    AttributeError,
                    OSError,
                    TypeError,
                    UnicodeError,
                    ValueError,
                ):
                    storage_state = None
        if storage_state is not None:
            reusable = self._owned_browsers[0] if self._owned_browsers else None
            context, jar_browser = open_ebay_jar_context(
                self._playwright,
                headless=HEADLESS,
                launch_options=launch_options,
                context_options=context_options,
                storage_state=storage_state,
                browser=reusable,
            )
            if jar_browser is not reusable:
                if reusable is not None:
                    self._owned_browsers.remove(reusable)
                self._owned_browsers.append(jar_browser)
            self._contexts[profile] = context
            print(
                "AUCTION_BROWSER_EBAY cdp=false "
                "storage_state=true "
                "persistent_profile=false "
                "channel=chrome "
                f"profile={profile}",
                flush=True,
            )
            return context

        raise RuntimeError(
            "eBay browser is unavailable: start ensure_ebay_owner.py or "
            "refresh the live local eBay session."
        )

    def replace_context(self, profile: str) -> BrowserContext:
        """Drop a cached context and reconnect without killing owner Chrome.

        Akamai stamps 403 cookies onto the live Playwright context. A new tab
        in that same context still sends them. Owned contexts can be rebuilt,
        but a borrowed CDP context must remain alive for the owner process.
        """
        existing = self._contexts.pop(profile, None)
        borrowed = profile in self._borrowed_profiles
        self._borrowed_profiles.discard(profile)
        if existing is not None and not borrowed:
            try:
                existing.close()
            except Exception:
                pass

        print(
            "AUCTION_BROWSER_REPLACE_CONTEXT "
            f"profile={profile} reuse_browser=1",
            flush=True,
        )
        return self.context(profile)

    def close(self) -> None:
        for profile, context in self._contexts.items():
            if profile not in self._borrowed_profiles:
                context.close()

        self._contexts.clear()
        self._borrowed_profiles.clear()
        self._cdp_browsers.clear()

        for owned in self._owned_browsers:
            try:
                owned.close()
            except Exception:
                pass
        self._owned_browsers.clear()

        if self._playwright:
            self._playwright.stop()
            self._playwright = None


browser = BrowserManager()
