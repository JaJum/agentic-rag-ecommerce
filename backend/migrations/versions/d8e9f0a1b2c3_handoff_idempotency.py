"""add handoff_tickets.idempotency_key

Revision ID: d8e9f0a1b2c3
Revises: c7d8e9f0a1b2
Create Date: 2026-12-08
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "d8e9f0a1b2c3"
down_revision: Union[str, None] = "c7d8e9f0a1b2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_table(bind, table: str) -> bool:
    return table in set(sa.inspect(bind).get_table_names())


def _columns(bind, table: str) -> set[str]:
    return {c["name"] for c in sa.inspect(bind).get_columns(table)}


def upgrade() -> None:
    bind = op.get_bind()
    if not _has_table(bind, "handoff_tickets"):
        return
    if "idempotency_key" not in _columns(bind, "handoff_tickets"):
        op.add_column(
            "handoff_tickets",
            sa.Column("idempotency_key", sa.String(length=128), nullable=True),
        )
    indexes = {i["name"] for i in sa.inspect(bind).get_indexes("handoff_tickets")}
    if "ix_handoff_idempotency" not in indexes:
        op.create_index(
            "ix_handoff_idempotency",
            "handoff_tickets",
            ["idempotency_key"],
            unique=True,
        )


def downgrade() -> None:
    bind = op.get_bind()
    if not _has_table(bind, "handoff_tickets"):
        return
    indexes = {i["name"] for i in sa.inspect(bind).get_indexes("handoff_tickets")}
    if "ix_handoff_idempotency" in indexes:
        op.drop_index("ix_handoff_idempotency", table_name="handoff_tickets")
    if "idempotency_key" in _columns(bind, "handoff_tickets"):
        op.drop_column("handoff_tickets", "idempotency_key")
