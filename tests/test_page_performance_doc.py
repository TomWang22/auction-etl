"""Live page-performance baseline and regression budgets."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOC = ROOT / "docs" / "page-performance.md"
DATA = ROOT / "docs" / "page-performance.json"
RUNNER = ROOT / "scripts" / "run_page_performance.py"

SPEC = importlib.util.spec_from_file_location("run_page_performance", RUNNER)
assert SPEC is not None and SPEC.loader is not None
MOD = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MOD)


def test_page_performance_doc_records_22_dec_live_run() -> None:
    text = DOC.read_text(encoding="utf-8")

    assert "Generated: `2026-12-22`" in text
    assert "https://localhost:8501" in text
    assert "Largest Contentful Paint" in text or "LCP" in text
    assert "CLS" in text
    assert "React" in text
    assert "heap" in text.lower()
    assert "Cold" in text
    assert "Warm" in text
    assert "long task" in text.lower() or "Long task" in text
    assert "0.1868" in text
    assert "0.1739" in text
    assert "/sales-by-pressing" in text
    assert "index-DMHqdPhw.js" in text


def test_page_performance_baseline_covers_every_live_page() -> None:
    payload = json.loads(DATA.read_text(encoding="utf-8"))

    assert payload["base"] == "https://localhost:8501"
    assert len(payload["pages"]) == 21
    assert len(payload["cold"]) == 21
    assert len(payload["warm"]) == 21
    assert len(payload["interactions"]) == 20
    assert payload["budgets"]["lcp_ms_max"] == 1000
    assert max(row["lcp_ms"] for row in payload["cold"]) <= 1000
    assert {row["path"] for row in payload["cold"]} == {page["path"] for page in payload["pages"]}


def test_regression_checker_accepts_the_recorded_live_run() -> None:
    baseline = json.loads(DATA.read_text(encoding="utf-8"))
    failures = MOD.check_against_baseline(baseline, baseline)

    assert failures == []


def test_regression_checker_flags_lcp_budget_breach() -> None:
    baseline = json.loads(DATA.read_text(encoding="utf-8"))
    broken = json.loads(DATA.read_text(encoding="utf-8"))
    broken["cold"][1]["lcp_ms"] = 1500
    failures = MOD.check_against_baseline(broken, baseline)

    assert any("LCP" in item for item in failures)
