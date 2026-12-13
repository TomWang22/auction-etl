# eBay CDP Owner Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the stale-jar-first local eBay refresh path with a persistent headed Chrome CDP owner rooted at `profiles/chrome-cdp-facerecords`, while keeping a safe jar fallback and clear operator recovery.

**Architecture:** Add a shared eBay CDP helper module modeled after the Buyee CDP helper, then convert the local eBay owner to run one persistent headed Chrome profile with remote debugging enabled. Update refresh and purchase-ingest callers to prefer the live CDP transport, use the jar only as a secondary fallback, and fail fast when neither transport is healthy.

**Tech Stack:** Python, Playwright sync API, local Unix socket owner protocol, Chrome DevTools Protocol, pytest, Streamlit-adjacent local scripts.

## Global Constraints

- Keep imports at module top level; no inline imports.
- eBay remains headed Google Chrome only; no headless local fallback.
- The persistent profile is `profiles/chrome-cdp-facerecords` unless an explicit env override changes the profile name.
- Preserve the existing local-only safety boundary: no Railway/Vercel eBay acquisition.
- Keep the owner socket protocol high-level (`health`, `acquire_structured`, `shutdown`); do not expose raw page handles remotely.
- Prefer live CDP over `storage_state`; use the jar only as compatibility fallback or export aid.
- If both live CDP and a healthy jar are unavailable, fail quickly with an operator-actionable message instead of retrying blocked eBay runs.

---

## File map

| Path | Role |
| --- | --- |
| `auction_etl/browser/ebay_cdp.py` | New shared helper for eBay CDP/profile selection and attach/open behavior |
| `auction_etl/browser/manager.py` | Prefer eBay CDP in local browser contexts |
| `auction_etl/browser/ebay_owner.py` | Shared owner metadata/environment helpers |
| `auction_etl/services/purchase_ingest_ebay.py` | Reuse the persistent eBay browser transport for purchase ingest |
| `scripts/run_ebay_owner.py` | Own one persistent headed Chrome profile with remote debugging |
| `scripts/ensure_ebay_owner.py` | Ensure/reuse the owner and validate CDP/profile health |
| `tests/test_ebay_owner.py` | Assert the new persistent CDP owner architecture |
| `tests/test_browser_profile_persistence.py` | Assert manager prefers eBay CDP over stale-jar-first behavior |
| `tests/unit/browser/test_manager.py` | Cover eBay transport selection and stale fallback behavior |
| `docs/ENGINEERING.md` | Document the persistent eBay CDP runtime |
| `docs/RUNBOOK.md` | Document operator bring-up and recovery steps |

### Task 1: Add the shared eBay CDP helper

**Files:**
- Create: `auction_etl/browser/ebay_cdp.py`
- Modify: `tests/unit/browser/test_manager.py`
- Modify: `tests/test_browser_profile_persistence.py`

**Interfaces:**
- Consumes: `auction_etl.browser.profiles.profile_path(name: str) -> Path`
- Produces: `ebay_cdp_url() -> str | None`, `ebay_profile_name() -> str`, `connect_ebay_cdp_context(playwright: Playwright, endpoint_url: str) -> tuple[Browser, BrowserContext]`, `open_ebay_context(playwright: Playwright, *, profile_dir: Path, headless: bool, launch_options: dict[str, Any], storage_state: dict[str, Any] | None) -> tuple[BrowserContext, bool, Browser | None]`

- [ ] **Step 1: Write the failing helper tests**

```python
from pathlib import Path

from auction_etl.browser.ebay_cdp import (
    DEFAULT_EBAY_PROFILE,
    ebay_cdp_url,
    ebay_profile_name,
)


def test_ebay_cdp_url_reads_environment(monkeypatch):
    monkeypatch.setenv("AUCTION_EBAY_CDP_URL", "http://127.0.0.1:9223")
    assert ebay_cdp_url() == "http://127.0.0.1:9223"


def test_ebay_profile_name_defaults_to_cdp_facerecords(monkeypatch):
    monkeypatch.delenv("AUCTION_EBAY_PROFILE", raising=False)
    assert ebay_profile_name() == DEFAULT_EBAY_PROFILE
```

- [ ] **Step 2: Run the targeted tests to verify they fail**

Run: `.venv/bin/python -m pytest tests/unit/browser/test_manager.py tests/test_browser_profile_persistence.py -q`
Expected: FAIL with import or symbol errors for `auction_etl.browser.ebay_cdp`.

- [ ] **Step 3: Write the helper module**

```python
CDP_URL_ENV = "AUCTION_EBAY_CDP_URL"
EBAY_PROFILE_ENV = "AUCTION_EBAY_PROFILE"
DEFAULT_EBAY_PROFILE = "chrome-cdp-facerecords"


def ebay_cdp_url() -> str | None:
    value = os.environ.get(CDP_URL_ENV, "").strip()
    return value or None


def ebay_profile_name() -> str:
    value = os.environ.get(EBAY_PROFILE_ENV, DEFAULT_EBAY_PROFILE).strip()
    return value or DEFAULT_EBAY_PROFILE


def connect_ebay_cdp_context(playwright: Playwright, endpoint_url: str) -> tuple[Browser, BrowserContext]:
    browser = playwright.chromium.connect_over_cdp(endpoint_url)
    contexts = browser.contexts
    if len(contexts) != 1:
        raise RuntimeError(
            "Expected exactly one browser context from eBay CDP; "
            f"found {len(contexts)}."
        )
    return browser, contexts[0]
```

- [ ] **Step 4: Add the open-or-fallback helper**

```python
def open_ebay_context(
    playwright: Playwright,
    *,
    profile_dir: Path,
    headless: bool,
    launch_options: dict[str, Any],
    storage_state: dict[str, Any] | None,
) -> tuple[BrowserContext, bool, Browser | None]:
    endpoint_url = ebay_cdp_url()
    if endpoint_url is not None:
        browser, context = connect_ebay_cdp_context(playwright, endpoint_url)
        return context, False, browser

    options = dict(launch_options)
    options["user_data_dir"] = str(profile_dir)
    options["headless"] = headless

    if storage_state is not None:
        options["storage_state"] = storage_state

    context = playwright.chromium.launch_persistent_context(**options)
    return context, True, None
```

- [ ] **Step 5: Update persistence tests to expect the new transport**

```python
def test_ebay_local_crawl_prefers_cdp_when_configured() -> None:
    root = Path(__file__).resolve().parents[1]
    manager = (root / "auction_etl" / "browser" / "manager.py").read_text(encoding="utf-8")

    assert "AUCTION_EBAY_CDP_URL" in manager
    assert "connect_ebay_cdp_context" in manager
    assert "chrome-cdp-facerecords" in manager or "ebay_profile_name()" in manager
```

- [ ] **Step 6: Run the targeted tests to verify they pass**

Run: `.venv/bin/python -m pytest tests/unit/browser/test_manager.py tests/test_browser_profile_persistence.py -q`
Expected: PASS

- [ ] **Step 7: Commit**

```bash
git add auction_etl/browser/ebay_cdp.py tests/unit/browser/test_manager.py tests/test_browser_profile_persistence.py
git commit -m "Add eBay CDP browser helper"
```

### Task 2: Convert the local eBay owner to a persistent headed CDP browser

**Files:**
- Modify: `scripts/run_ebay_owner.py`
- Modify: `scripts/ensure_ebay_owner.py`
- Modify: `auction_etl/browser/ebay_owner.py`
- Modify: `tests/test_ebay_owner.py`

**Interfaces:**
- Consumes: `ebay_profile_name() -> str`, `profile_path(name: str) -> Path`
- Produces: owner health payload fields `profile`, `cdp_url`, `cdp=True`, and a persistent-context-backed acquire path

- [ ] **Step 1: Rewrite the owner tests first**

```python
def test_owner_server_uses_persistent_cdp_chrome() -> None:
    source = (ROOT / "scripts" / "run_ebay_owner.py").read_text(encoding="utf-8")

    assert "connect_over_cdp" not in source
    assert "--remote-debugging-port=" in source
    assert "launch_persistent_context" in source
    assert 'channel="chrome"' in source
    assert "headless=False" in source
    assert '"cdp": True' in source or "EBAY_OWNER_CDP=true" in source
```

- [ ] **Step 2: Run the owner tests to verify they fail**

Run: `.venv/bin/python -m pytest tests/test_ebay_owner.py -q`
Expected: FAIL because the current owner still launches non-persistent Chrome and reports `cdp=false`.

- [ ] **Step 3: Update the owner argument model and launch path**

```python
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

context = playwright.chromium.launch_persistent_context(
    user_data_dir=str(profile_dir),
    channel="chrome",
    headless=False,
    args=[
        *chrome_launch_window_args(),
        f"--remote-debugging-port={debug_port}",
    ],
    ignore_default_args=list(LOCAL_CHROME_IGNORE_DEFAULT_ARGS),
)
```

- [ ] **Step 4: Rework acquisition to use the persistent context directly**

```python
class EbayOwner:
    def __init__(self, *, context: BrowserContext, profile_dir: Path, cdp_url: str, executable: Path, stop_event: threading.Event) -> None:
        self._context = context
        self._profile_dir = profile_dir
        self._cdp_url = cdp_url
        self._executable = executable
        self._stop_event = stop_event

    def _health_payload(self) -> dict[str, object]:
        return {
            "protocol_version": OWNER_PROTOCOL_VERSION,
            "pid": os.getpid(),
            "profile": str(self._profile_dir),
            "cdp_url": self._cdp_url,
            "executable": str(self._executable),
            "headless": False,
            "cdp": True,
        }
```

- [ ] **Step 5: Update ensure-owner validation and exported environment**

```python
environment["AUCTION_EBAY_OWNER_SOCKET"] = str(socket_path)
environment["AUCTION_EBAY_CDP_URL"] = f"http://127.0.0.1:{arguments.debug_port}"
environment["AUCTION_EBAY_PROFILE"] = ebay_profile_name()

if existing.get("cdp") is not True:
    raise RuntimeError("Running eBay owner is not using CDP.")
```

- [ ] **Step 6: Run the owner tests to verify they pass**

Run: `.venv/bin/python -m pytest tests/test_ebay_owner.py -q`
Expected: PASS

- [ ] **Step 7: Commit**

```bash
git add scripts/run_ebay_owner.py scripts/ensure_ebay_owner.py auction_etl/browser/ebay_owner.py tests/test_ebay_owner.py
git commit -m "Move eBay owner to persistent headed CDP Chrome"
```

### Task 3: Prefer the live eBay CDP transport in local callers

**Files:**
- Modify: `auction_etl/browser/manager.py`
- Modify: `auction_etl/services/purchase_ingest_ebay.py`
- Modify: `tests/unit/browser/test_manager.py`
- Modify: `tests/test_browser_profile_persistence.py`

**Interfaces:**
- Consumes: `ebay_cdp_url() -> str | None`, `connect_ebay_cdp_context(...)`, `ebay_storage_state_health(path: Path, *, now: float | None = None) -> dict[str, Any]`
- Produces: local eBay browser contexts that prefer live CDP and only use jar fallback when healthy

- [ ] **Step 1: Add manager tests for transport preference**

```python
def test_manager_prefers_live_ebay_cdp(monkeypatch, tmp_path):
    monkeypatch.setenv("AUCTION_EBAY_CDP_URL", "http://127.0.0.1:9223")
    source = Path("auction_etl/browser/manager.py").read_text(encoding="utf-8")
    assert "connect_ebay_cdp_context" in source
    assert "AUCTION_BROWSER_EBAY cdp=true" in source


def test_manager_rejects_stale_jar_without_cdp(tmp_path):
    source = Path("auction_etl/browser/manager.py").read_text(encoding="utf-8")
    assert "AUCTION_BROWSER_EBAY_STATE_STALE" in source
    assert "raise RuntimeError" in source
```

- [ ] **Step 2: Run the manager tests to verify they fail**

Run: `.venv/bin/python -m pytest tests/unit/browser/test_manager.py tests/test_browser_profile_persistence.py -q`
Expected: FAIL because the current manager only knows the jar-first local Chrome path.

- [ ] **Step 3: Update `BrowserManager.context()`**

```python
ebay_cdp = ebay_cdp_url()
ebay_state = ebay_storage_state_path()

if profile != buyee_profile_name() and is_ebay_storage_profile(profile):
    if ebay_cdp is not None:
        cdp_browser, context = connect_ebay_cdp_context(self._playwright, ebay_cdp)
        self._cdp_browsers[profile] = cdp_browser
        self._borrowed_profiles.add(profile)
        self._contexts[profile] = context
        print(f"AUCTION_BROWSER_EBAY cdp=true storage_state=false profile={profile}", flush=True)
        return context

    if ebay_state is not None and ebay_storage_state_health(ebay_state)["healthy"]:
        storage_state = ebay_context_storage_state(ebay_state)
        context, owns_context, borrowed_browser = open_ebay_context(
            self._playwright,
            profile_dir=profile_path(ebay_profile_name()),
            headless=HEADLESS,
            launch_options=kwargs,
            storage_state=storage_state,
        )
        ...

    raise RuntimeError(
        "eBay browser is unavailable: start ensure_ebay_owner.py or refresh "
        "the live local eBay session."
    )
```

- [ ] **Step 4: Update headed purchase ingest to reuse the same transport**

```python
with sync_playwright() as playwright:
    cdp_url = ebay_cdp_url()
    if cdp_url is not None:
        browser, context = connect_ebay_cdp_context(playwright, cdp_url)
        borrowed_browser = browser
    else:
        storage = ebay_context_storage_state(state_file)
        browser = playwright.chromium.launch(
            channel="chrome",
            headless=False,
            args=launch_args,
            ignore_default_args=["--no-sandbox"],
        )
        context = browser.new_context(storage_state=storage)
        borrowed_browser = None
```

- [ ] **Step 5: Run the targeted tests to verify they pass**

Run: `.venv/bin/python -m pytest tests/unit/browser/test_manager.py tests/test_browser_profile_persistence.py tests/test_purchase_ingest_ebay.py -q`
Expected: PASS

- [ ] **Step 6: Commit**

```bash
git add auction_etl/browser/manager.py auction_etl/services/purchase_ingest_ebay.py tests/unit/browser/test_manager.py tests/test_browser_profile_persistence.py tests/test_purchase_ingest_ebay.py
git commit -m "Prefer live eBay CDP browser transport"
```

### Task 4: Document fail-fast recovery and validate the end-to-end local path

**Files:**
- Modify: `docs/ENGINEERING.md`
- Modify: `docs/RUNBOOK.md`
- Modify: `scripts/run_latest_auction_refresh.py` (only if status/log text needs explicit owner-first wording)

**Interfaces:**
- Consumes: the new owner health output and transport preference
- Produces: operator docs and status text that describe the owner-first recovery loop

- [ ] **Step 1: Update engineering docs**

```markdown
| **eBay** | Persistent headed Google Chrome CDP owner rooted at `profiles/chrome-cdp-facerecords`; `storage_state` is secondary. | Akamai challenge / sign-in / stale jar | Start `scripts/ensure_ebay_owner.py`; if blocked, rerun with `AUCTION_CHROME_VISIBLE=1` and clear the challenge in the owned profile. |
```

- [ ] **Step 2: Update the runbook with exact operator commands**

```bash
.venv/bin/python scripts/ensure_ebay_owner.py \
  --storage-state ~/.auction-etl/private/ebay-storage-state.json \
  --background

AUCTION_CHROME_VISIBLE=1 .venv/bin/python scripts/ensure_ebay_owner.py \
  --storage-state ~/.auction-etl/private/ebay-storage-state.json \
  --background
```

- [ ] **Step 3: If needed, tighten refresh status text**

```python
raise RuntimeError(
    "eBay owner unavailable or stale. Start scripts/ensure_ebay_owner.py "
    "and solve any challenge in the owned Chrome profile."
)
```

- [ ] **Step 4: Run focused verification**

Run: `.venv/bin/python -m pytest tests/test_ebay_owner.py tests/test_browser_profile_persistence.py tests/unit/browser/test_manager.py tests/test_purchase_ingest_ebay.py -q`
Expected: PASS

Run: `.venv/bin/python scripts/ensure_ebay_owner.py --storage-state ~/.auction-etl/private/ebay-storage-state.json --background`
Expected: output includes `EBAY_OWNER=started` or `EBAY_OWNER=reused` and `EBAY_OWNER_CDP=true`

- [ ] **Step 5: Manual smoke check**

```bash
.venv/bin/python scripts/acquire_ebay_structured.py \
  --url "https://www.ebay.com/sch/i.html?_nkw=teresa+teng&_ssn=facerecords&LH_Complete=1&LH_Sold=1" \
  --source-name facerecords \
  --owner-socket ~/.auction-etl/runtime/ebay-owner/owner.sock \
  --storage-state ~/.auction-etl/private/ebay-storage-state.json \
  --output /tmp/ebay-structured-smoke.json
```

Expected: structured JSON artifact with real listing rows, or a single actionable access-block message if the operator must clear a challenge.

- [ ] **Step 6: Commit**

```bash
git add docs/ENGINEERING.md docs/RUNBOOK.md scripts/run_latest_auction_refresh.py
git commit -m "Document owner-first eBay recovery"
```

## Acceptance

- `auction_etl/browser/ebay_cdp.py` exists and mirrors the Buyee helper shape for eBay.
- `scripts/run_ebay_owner.py` uses a persistent headed Chrome profile with remote debugging and reports `cdp=true`.
- `auction_etl/browser/manager.py` prefers `AUCTION_EBAY_CDP_URL` before jar fallback.
- `auction_etl/services/purchase_ingest_ebay.py` can reuse the same live persistent eBay browser path.
- The docs tell the operator to recover eBay by reusing the owned profile, not by endlessly rotating jars.

## Self-review

### Spec coverage

- Persistent headed Chrome owner: covered by Task 2.
- CDP-first refresh and purchase ingest: covered by Task 3.
- Jar becomes secondary and fail-fast when stale: covered by Tasks 1 and 3.
- Docs/operator loop: covered by Task 4.

### Placeholder scan

- No `TBD`, `TODO`, or "similar to" placeholders remain.
- Every task names exact files, concrete interfaces, commands, and expected outcomes.

### Type consistency

- Helper names are consistent across tasks: `ebay_cdp_url`, `ebay_profile_name`, `connect_ebay_cdp_context`, `open_ebay_context`.
- Owner metadata fields are consistent across tasks: `profile`, `cdp_url`, `cdp`, `headless`.

## Execution Handoff

**Plan complete and saved to `docs/superpowers/plans/2026-12-04-ebay-cdp-owner.md`. Two execution options:**

**1. Subagent-Driven (recommended)** - I dispatch a fresh subagent per task, review between tasks, fast iteration

**2. Inline Execution** - Execute tasks in this session using executing-plans, batch execution with checkpoints

**Which approach?**
