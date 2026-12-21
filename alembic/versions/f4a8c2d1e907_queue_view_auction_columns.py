"""Project the assignment queue from warehouse.auction columns.

Revision ID: f4a8c2d1e907
Revises: e8f3c1a0b7d2
"""

from __future__ import annotations

from pathlib import Path

from alembic import op
from sqlalchemy import text


revision = "f4a8c2d1e907"
down_revision = "e8f3c1a0b7d2"
branch_labels = None
depends_on = None


def _sql(filename: str) -> str:
    """Read migration SQL stored beside this revision."""

    return Path(__file__).with_name(filename).read_text(encoding="utf-8")


def upgrade() -> None:
    """Stop building per-row JSON to read auction display columns."""

    op.get_bind().execute(
        text(_sql("f4a8c2d1e907_queue_view_auction_columns_up.sql"))
    )


def downgrade() -> None:
    """Restore the JSON-extract assignment queue view."""

    op.get_bind().execute(
        text(_sql("f4a8c2d1e907_queue_view_auction_columns_down.sql"))
    )
