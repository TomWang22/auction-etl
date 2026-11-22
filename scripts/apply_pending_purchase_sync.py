#!/usr/bin/env python3
"""Apply durable pending purchases via one-click sync (auto-shelf + leftovers).

Example:
  .venv/bin/python scripts/apply_pending_purchase_sync.py \\
    --account-id 5e73893d-57f1-51be-941c-bee6885d8955 \\
    --user-id 9ea436de-7c27-5f4e-abd7-93f513042799
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from auction_etl.database.session import engine
from auction_etl.services.collection_shelf import ensure_owned_copy_table
from auction_etl.services.purchase_ingest_queue import load_pending_purchases
from auction_etl.services.purchase_sync_apply import apply_purchase_sync


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--account-id", required=True)
    parser.add_argument("--user-id", required=True)
    args = parser.parse_args()

    pending = load_pending_purchases(args.account_id)
    print(f"pending={len(pending)}", flush=True)
    if not pending:
        print("Nothing in the durable pending queue.", flush=True)
        return 0

    ensure_owned_copy_table(engine)
    result = apply_purchase_sync(
        engine,
        account_id=args.account_id,
        user_id=args.user_id,
        purchases=pending,
    )
    print(result.note, flush=True)
    print(
        f"shelved={result.shelved_count} "
        f"review={result.review_count} "
        f"skipped={result.skipped_count}",
        flush=True,
    )
    if result.review_purchases:
        for row in result.review_purchases[:10]:
            print(
                f"  review {row.external_id}: {row.title[:80]}",
                flush=True,
            )
        if len(result.review_purchases) > 10:
            print(
                f"  …and {len(result.review_purchases) - 10} more",
                flush=True,
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
