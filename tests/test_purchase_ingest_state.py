"""Durable dismiss/watermark state for headed purchase ingest."""

from __future__ import annotations

from pathlib import Path

from auction_etl.services.purchase_ingest_state import (
    dismiss_package,
    is_dismissed,
    load_purchase_ingest_state,
    save_purchase_ingest_state,
    undismiss_package,
)


def test_dismiss_and_undismiss_package_round_trip(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("AUCTION_PURCHASE_INGEST_STATE_DIR", str(tmp_path))
    account_id = "5e73893d-57f1-51be-941c-bee6885d8955"

    state = load_purchase_ingest_state(account_id)
    assert not is_dismissed(state, "K2605299391")

    state = dismiss_package(state, "K2605299391")
    save_purchase_ingest_state(account_id, state)

    reloaded = load_purchase_ingest_state(account_id)
    assert is_dismissed(reloaded, "K2605299391")
    assert not is_dismissed(reloaded, "K2610013336")

    reloaded = undismiss_package(reloaded, "K2605299391")
    save_purchase_ingest_state(account_id, reloaded)
    assert not is_dismissed(load_purchase_ingest_state(account_id), "K2605299391")


def test_leave_out_pending_ids_helper() -> None:
    from auction_etl.services.purchase_ingest_state import leave_out_pending_ids

    pending = ["a", "b", "c"]
    done = {"b"}
    assert leave_out_pending_ids(pending, done, ["a", "c"]) == {"a", "b", "c"}
    assert leave_out_pending_ids(pending, done, ["*"]) == {"a", "b", "c"}
