"""Product-wide transport benchmark artifact must stay current."""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOC = ROOT / "docs" / "transport-benchmark.md"
DATA = ROOT / "docs" / "transport-benchmark.json"
RUNNER = ROOT / "scripts" / "run_transport_benchmark.py"
README = ROOT / "README.md"
ENGINEERING = ROOT / "docs" / "ENGINEERING.md"


def test_transport_benchmark_doc_records_21_dec_product_wide_run() -> None:
    text = DOC.read_text(encoding="utf-8")

    assert "Generated: `2026-12-21`" in text
    assert "nearest-rank" in text.lower() or "Nearest-rank" in text
    assert "No interpolation" in text
    assert "p100 = max" in text
    assert "loadtest@example.invalid" in text
    assert "3,465" in text
    assert "Fails: **0**" in text
    assert "55 GETs" in text
    assert "13.670" in text
    assert "207.801" in text
    assert "/api/library/normalize/queue" in text
    assert "/api/auth/me` unauth" in text
    assert "165 / 165" in text
    assert "e05eb3410e89f5755dd71bf0dcc1df5bbe22a0bf9ec0ad33020d2b6589abbba5" in text
    assert "5012.591" in text
    assert "HTTP/1.1" in text
    assert "HTTP/2" in text
    assert "HTTP/3" in text
    assert "NodePort 30443" in text


def test_transport_benchmark_json_matches_live_and_docker_runs() -> None:
    payload = json.loads(DATA.read_text(encoding="utf-8"))

    assert payload["account"] == "loadtest@example.invalid"
    assert payload["live"]["n"] == 3465
    assert payload["live"]["fails"] == 0
    assert payload["live"]["route_count"] == 55
    assert len(payload["live"]["routes"]) == 55
    assert payload["live"]["mixed"]["http2"]["p50"] == 13.67
    assert payload["docker_8521"]["fails"] == 1
    assert payload["docker_8521"]["fail_sample"]["status"] == "502"
    assert payload["pcap"]["sha256"] == (
        "e05eb3410e89f5755dd71bf0dcc1df5bbe22a0bf9ec0ad33020d2b6589abbba5"
    )
    me = [row for row in payload["live"]["routes"] if row["path"] == "/api/auth/me"]
    assert {row["expect"] for row in me} == {"401", "200"}


def test_docs_and_runner_point_at_the_transport_artifact() -> None:
    readme = README.read_text(encoding="utf-8")
    engineering = ENGINEERING.read_text(encoding="utf-8")
    runner = RUNNER.read_text(encoding="utf-8")

    assert "docs/transport-benchmark.md" in readme
    assert "transport-benchmark.md" in engineering
    assert "loadtest@example.invalid" in runner
    assert "nearest-rank, no interpolation, p100 = max" in runner
